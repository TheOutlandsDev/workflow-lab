"""PostgreSQL adapter for a disposable, socket-only synthetic preview."""
from __future__ import annotations

import os
import pwd
import stat
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.errors import UniqueViolation
from psycopg.rows import dict_row

from tmo_domain.foundation import (
    Conflict, Customer, Estimate, EstimateRevision, InvalidWorkflow, Job, NotFound,
    Property, required_text,
)
from tmo_domain.pricing import DraftCalculation, EstimateLine, PricingPolicy, calculate_draft
from tmo_api.security import AuditEvent, current_audit_actor, safe_resource_id


def _uuid(value: str, kind: str) -> UUID:
    try:
        return UUID(str(value))
    except (ValueError, TypeError):
        raise NotFound(kind) from None


def _one(connection, query: str, values: tuple, kind: str):
    row = connection.execute(query, values).fetchone()
    if row is None:
        raise NotFound(kind)
    return row


def _customer(row) -> Customer:
    return Customer(str(row["id"]), row["name"], row["email"], row["phone"], row["version"])


def _property(row) -> Property:
    return Property(str(row["id"]), str(row["customer_id"]), row["address"], row["version"])


def _job(row) -> Job:
    return Job(str(row["id"]), row["job_number"], str(row["customer_id"]),
               str(row["property_id"]), row["category"], row["scope_summary"],
               row["status"], row["version"])


def _estimate(row) -> Estimate:
    return Estimate(str(row["id"]), str(row["job_id"]), row["estimate_number"],
                    str(row["current_revision_id"]))


class PostgresSyntheticRepository:
    """Uses one transaction per write; accepts only the private test socket."""

    persistent = True
    transactional_audit = True

    def __init__(self, socket_dir: str, port: int = 8792) -> None:
        path = Path(socket_dir)
        if not path.is_absolute() or path.is_symlink() or path.name != "socket" or port != 8792:
            raise RuntimeError("synthetic PostgreSQL requires its private Unix socket")
        path = path.resolve(strict=True)
        if not path.parent.name.startswith("tmo-pg-"):
            raise RuntimeError("synthetic PostgreSQL socket must be in a disposable cluster")
        for directory in (path, path.parent):
            info = directory.stat()
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                raise RuntimeError("synthetic PostgreSQL directories must be private")
        if not stat.S_ISSOCK((path / f".s.PGSQL.{port}").stat().st_mode):
            raise RuntimeError("synthetic PostgreSQL socket is unavailable")
        self._connection_kwargs = {
            "dbname": "postgres", "user": pwd.getpwuid(os.getuid()).pw_name,
            "host": str(path), "port": port, "row_factory": dict_row,
            "connect_timeout": 2,
        }

    def _connect(self):
        return psycopg.connect(**self._connection_kwargs)

    @property
    def audit_sink(self):
        return self

    @staticmethod
    def _insert_audit(connection, event: AuditEvent) -> None:
        connection.execute(
            "INSERT INTO audit_events(id,occurred_at,actor_id,actor_roles,request_id,"
            "action,resource_type,resource_id,outcome) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (uuid4(), event.occurred_at, event.actor_id, list(event.actor_roles),
             UUID(event.request_id), event.action, event.resource_type,
             safe_resource_id(event.resource_id), event.outcome),
        )

    def append(self, event: AuditEvent) -> None:
        """Authorization/denial events commit independently of business writes."""
        with self._connect() as connection:
            self._insert_audit(connection, event)

    def _audit_success(self, connection, action: str, kind: str,
                       identity: UUID) -> None:
        """One write success event shares the business transaction and rollback."""
        actor = current_audit_actor()
        self._insert_audit(connection, AuditEvent(
            datetime.now(timezone.utc), actor.subject_id, actor.roles,
            actor.request_id, action, kind, safe_resource_id(str(identity)),
            "SUCCEEDED"))

    @staticmethod
    def _revision(connection, row) -> EstimateRevision:
        rows = connection.execute(
            "SELECT category,description,quantity,unit_cost,labor_base_rate,"
            "labor_burden_amount,source_note FROM estimate_line_items "
            "WHERE revision_id=%s ORDER BY position", (row["id"],)).fetchall()
        lines = tuple(EstimateLine(**line) for line in rows)
        policy = None
        if row["policy_version"] is not None:
            policy = PricingPolicy(
                version=row["policy_version"], method=row["policy_method"],
                rate=row["policy_rate"], contingency_rate=row["contingency_rate"],
                overhead_rate=row["overhead_rate"], tax_mode=row["tax_mode"],
                confirmed=False,
            )
        return EstimateRevision(
            str(row["id"]), str(row["estimate_id"]), row["revision_no"],
            row["scope"], lines, policy, row["state"], row["version"],
        )

    def _insert_line(self, connection, revision_id: UUID, position: int,
                     line: EstimateLine) -> None:
        connection.execute(
            "INSERT INTO estimate_line_items(id,revision_id,position,category,"
            "description,quantity,unit_cost,labor_base_rate,labor_burden_amount,source_note) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (uuid4(), revision_id, position, line.category, line.description,
             line.quantity, line.unit_cost, line.labor_base_rate,
             line.labor_burden_amount, line.source_note),
        )

    def create_customer(self, name: str, email: str = "", phone: str = "") -> Customer:
        name = required_text(name, "customer name", 200)
        email, phone = email.strip().lower(), phone.strip()
        if len(email) > 254 or len(phone) > 40:
            raise InvalidWorkflow("customer contact exceeds supported length")
        with self._connect() as connection:
            if email or phone:
                row = connection.execute(
                    "SELECT id FROM customers WHERE "
                    "(%s <> '' AND lower(email)=%s) OR (%s <> '' AND phone=%s) LIMIT 1",
                    (email, email, phone, phone),
                ).fetchone()
                if row:
                    raise Conflict(f"duplicate candidate: {row['id']}")
            try:
                row = connection.execute(
                    "INSERT INTO customers(id,name,email,phone) VALUES (%s,%s,%s,%s) "
                    "RETURNING *", (uuid4(), name, email, phone),
                ).fetchone()
            except UniqueViolation:
                raise Conflict("duplicate customer contact") from None
            self._audit_success(connection, "customer.create", "customer", row["id"])
            return _customer(row)

    def duplicate_candidates(self, name: str = "", email: str = "",
                             phone: str = "") -> list[Customer]:
        name, email, phone = name.strip(), email.strip().lower(), phone.strip()
        conditions, values = [], []
        if name:
            conditions.append("lower(name)=lower(%s)")
            values.append(name)
        if email:
            conditions.append("lower(email)=%s")
            values.append(email)
        if phone:
            conditions.append("phone=%s")
            values.append(phone)
        if not conditions:
            return []
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM customers WHERE " + " OR ".join(conditions)
                + " ORDER BY lower(name),id", tuple(values),
            ).fetchall()
            return [_customer(row) for row in rows]

    def list_customers(self) -> list[Customer]:
        with self._connect() as connection:
            return [_customer(row) for row in connection.execute(
                "SELECT * FROM customers ORDER BY created_at,id").fetchall()]

    def get_customer(self, customer_id: str) -> Customer:
        with self._connect() as connection:
            return _customer(_one(connection, "SELECT * FROM customers WHERE id=%s",
                                  (_uuid(customer_id, "customer"),), "customer"))

    def add_property(self, customer_id: str, address: str) -> Property:
        customer_uuid = _uuid(customer_id, "customer")
        address = required_text(address, "service address", 300)
        with self._connect() as connection:
            _one(connection, "SELECT id FROM customers WHERE id=%s", (customer_uuid,), "customer")
            try:
                row = connection.execute(
                    "INSERT INTO properties(id,customer_id,address) VALUES (%s,%s,%s) "
                    "RETURNING *", (uuid4(), customer_uuid, address),
                ).fetchone()
            except UniqueViolation:
                raise Conflict("duplicate property candidate") from None
            self._audit_success(connection, "property.create", "property", row["id"])
            return _property(row)

    def list_properties(self, customer_id: str) -> list[Property]:
        customer_uuid = _uuid(customer_id, "customer")
        with self._connect() as connection:
            _one(connection, "SELECT id FROM customers WHERE id=%s", (customer_uuid,), "customer")
            rows = connection.execute(
                "SELECT * FROM properties WHERE customer_id=%s ORDER BY lower(address),id",
                (customer_uuid,),
            ).fetchall()
            return [_property(row) for row in rows]

    def get_property(self, property_id: str) -> Property:
        with self._connect() as connection:
            return _property(_one(connection, "SELECT * FROM properties WHERE id=%s",
                                  (_uuid(property_id, "property"),), "property"))

    def create_job(self, customer_id: str, property_id: str, category: str,
                   scope_summary: str) -> Job:
        customer_uuid = _uuid(customer_id, "customer")
        property_uuid = _uuid(property_id, "property")
        if category not in ("HVAC", "PLUMBING", "BOILER", "MECHANICAL"):
            raise InvalidWorkflow("unsupported job category")
        scope_summary = required_text(scope_summary, "job scope")
        with self._connect() as connection:
            _one(connection, "SELECT id FROM customers WHERE id=%s", (customer_uuid,), "customer")
            prop = _one(connection, "SELECT customer_id FROM properties WHERE id=%s",
                        (property_uuid,), "property")
            if prop["customer_id"] != customer_uuid:
                raise InvalidWorkflow("property_customer_mismatch")
            number = connection.execute(
                "SELECT nextval('synthetic_job_number_seq') AS value").fetchone()["value"]
            row = connection.execute(
                "INSERT INTO jobs(id,job_number,customer_id,property_id,category,"
                "scope_summary) VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
                (uuid4(), f"SYN-J-{number:06d}", customer_uuid, property_uuid,
                 category, scope_summary),
            ).fetchone()
            self._audit_success(connection, "job.create", "job", row["id"])
            return _job(row)

    def list_jobs(self) -> list[Job]:
        with self._connect() as connection:
            return [_job(row) for row in connection.execute(
                "SELECT * FROM jobs ORDER BY created_at,id").fetchall()]

    def list_jobs_by_ids(self, job_ids: frozenset[str]) -> list[Job]:
        """Keep assigned-record selection in SQL, before rows reach the API."""
        ids = []
        for value in job_ids:
            try:
                ids.append(UUID(value))
            except (ValueError, TypeError, AttributeError):
                continue
        if not ids:
            return []
        with self._connect() as connection:
            return [_job(row) for row in connection.execute(
                "SELECT * FROM jobs WHERE id = ANY(%s::uuid[]) ORDER BY created_at,id",
                (ids,)).fetchall()]

    def get_job(self, job_id: str) -> Job:
        with self._connect() as connection:
            return _job(_one(connection, "SELECT * FROM jobs WHERE id=%s",
                             (_uuid(job_id, "job"),), "job"))

    def create_estimate(self, job_id: str) -> tuple[Estimate, EstimateRevision]:
        job_uuid = _uuid(job_id, "job")
        with self._connect() as connection:
            _one(connection, "SELECT id FROM jobs WHERE id=%s", (job_uuid,), "job")
            number = connection.execute(
                "SELECT nextval('synthetic_estimate_number_seq') AS value").fetchone()["value"]
            estimate_id, revision_id = uuid4(), uuid4()
            estimate_row = connection.execute(
                "INSERT INTO estimates(id,job_id,estimate_number,current_revision_id) "
                "VALUES (%s,%s,%s,%s) RETURNING *",
                (estimate_id, job_uuid, f"SYN-E-{number:06d}", revision_id),
            ).fetchone()
            revision_row = connection.execute(
                "INSERT INTO estimate_revisions(id,estimate_id,revision_no) "
                "VALUES (%s,%s,1) RETURNING *", (revision_id, estimate_id),
            ).fetchone()
            self._audit_success(connection, "estimate.create", "estimate", estimate_id)
            return _estimate(estimate_row), self._revision(connection, revision_row)

    def get_estimate(self, estimate_id: str) -> Estimate:
        with self._connect() as connection:
            return _estimate(_one(connection, "SELECT * FROM estimates WHERE id=%s",
                                  (_uuid(estimate_id, "estimate"),), "estimate"))

    def list_estimates(self, job_id: str) -> list[Estimate]:
        job_uuid = _uuid(job_id, "job")
        with self._connect() as connection:
            _one(connection, "SELECT id FROM jobs WHERE id=%s", (job_uuid,), "job")
            rows = connection.execute(
                "SELECT * FROM estimates WHERE job_id=%s ORDER BY estimate_number,id",
                (job_uuid,),
            ).fetchall()
            return [_estimate(row) for row in rows]

    def get_estimate_snapshot(self, estimate_id: str) -> tuple[Estimate, EstimateRevision]:
        with self._connect() as connection:
            # Keep the estimate pointer, revision header, and lines in one MVCC snapshot.
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            estimate_row = _one(connection, "SELECT * FROM estimates WHERE id=%s",
                                (_uuid(estimate_id, "estimate"),), "estimate")
            revision_row = _one(connection, "SELECT * FROM estimate_revisions WHERE id=%s",
                                (estimate_row["current_revision_id"],), "revision")
            return _estimate(estimate_row), self._revision(connection, revision_row)

    def get_revision(self, revision_id: str) -> EstimateRevision:
        with self._connect() as connection:
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            row = _one(connection, "SELECT * FROM estimate_revisions WHERE id=%s",
                       (_uuid(revision_id, "revision"),), "revision")
            return self._revision(connection, row)

    def update_draft(self, revision_id: str, expected_version: int, scope: str,
                     lines: tuple[EstimateLine, ...],
                     policy: PricingPolicy | None) -> EstimateRevision:
        revision_uuid = _uuid(revision_id, "revision")
        scope = required_text(scope, "estimate scope", 3000)
        if len(lines) > 200:
            raise InvalidWorkflow("too many estimate lines")
        for line in lines:
            line.validate()
            if len(line.source_note) > 500:
                raise InvalidWorkflow("line source note exceeds supported length")
        if policy is not None:
            policy.validate()
            policy = replace(policy, confirmed=False, tax_mode="UNDETERMINED")
        with self._connect() as connection:
            prior = _one(connection,
                         "SELECT * FROM estimate_revisions WHERE id=%s FOR UPDATE",
                         (revision_uuid,), "revision")
            if prior["state"] == "SUPERSEDED":
                raise Conflict("revision superseded by a newer draft")
            if prior["state"] != "DRAFT":
                raise InvalidWorkflow("revision is frozen")
            if prior["version"] != expected_version:
                raise Conflict("revision version conflict")
            connection.execute("DELETE FROM estimate_line_items WHERE revision_id=%s",
                               (revision_uuid,))
            row = connection.execute(
                "UPDATE estimate_revisions SET scope=%s,policy_version=%s,"
                "policy_method=%s,policy_rate=%s,contingency_rate=%s,overhead_rate=%s,"
                "tax_mode='UNDETERMINED',policy_confirmed=false,version=version+1,"
                "updated_at=now() WHERE id=%s RETURNING *",
                (scope, policy.version if policy else None, policy.method if policy else None,
                 policy.rate if policy else None,
                 policy.contingency_rate if policy else None,
                 policy.overhead_rate if policy else None, revision_uuid),
            ).fetchone()
            for position, line in enumerate(lines):
                self._insert_line(connection, revision_uuid, position, line)
            self._audit_success(connection, "estimate.edit", "revision", revision_uuid)
            return self._revision(connection, row)

    def new_revision(self, estimate_id: str, expected_revision_id: str,
                     expected_version: int) -> EstimateRevision:
        estimate_uuid = _uuid(estimate_id, "estimate")
        expected_uuid = _uuid(expected_revision_id, "revision")
        with self._connect() as connection:
            estimate = _one(connection, "SELECT * FROM estimates WHERE id=%s FOR UPDATE",
                            (estimate_uuid,), "estimate")
            if estimate["current_revision_id"] != expected_uuid:
                raise Conflict("estimate revision conflict")
            old = _one(connection,
                       "SELECT * FROM estimate_revisions WHERE id=%s FOR UPDATE",
                       (expected_uuid,), "revision")
            if old["state"] != "DRAFT":
                raise InvalidWorkflow("only current draft can be copied in preview")
            if old["version"] != expected_version:
                raise Conflict("revision version conflict")
            old_lines = self._revision(connection, old).lines
            connection.execute(
                "UPDATE estimate_revisions SET state='SUPERSEDED',version=version+1,"
                "updated_at=now() WHERE id=%s", (expected_uuid,),
            )
            new_id = uuid4()
            row = connection.execute(
                "INSERT INTO estimate_revisions(id,estimate_id,revision_no,scope,state,"
                "policy_version,policy_method,policy_rate,contingency_rate,overhead_rate,"
                "tax_mode,policy_confirmed,version) "
                "SELECT %s,estimate_id,revision_no+1,scope,'DRAFT',policy_version,"
                "policy_method,policy_rate,contingency_rate,overhead_rate,"
                "'UNDETERMINED',false,1 FROM estimate_revisions WHERE id=%s RETURNING *",
                (new_id, expected_uuid),
            ).fetchone()
            for position, line in enumerate(old_lines):
                self._insert_line(connection, new_id, position, line)
            connection.execute(
                "UPDATE estimates SET current_revision_id=%s WHERE id=%s",
                (new_id, estimate_uuid),
            )
            self._audit_success(connection, "estimate.copy", "revision", new_id)
            return self._revision(connection, row)

    def calculate(self, revision_id: str, expected_version: int | None = None) -> DraftCalculation:
        revision = self.get_revision(revision_id)
        if expected_version is not None and revision.version != expected_version:
            raise Conflict("revision version conflict")
        if revision.policy is None:
            raise InvalidWorkflow("draft pricing policy required")
        return calculate_draft(revision.lines, revision.policy)
