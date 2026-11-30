"""Synthetic authorization seam; no login, credentials, or deployable identity provider.

Only code that constructs the FastAPI app may supply principals. Request headers are
never accepted as identities. A production adapter must verify individual sessions
and persist grants and audit events before this seam can protect real records.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
import re
from threading import Lock
from typing import Callable, Literal, Protocol
from uuid import UUID, uuid4

from fastapi import HTTPException, Request

from tmo_domain.foundation import FoundationStore, Job


Role = Literal["OWNER", "OPERATIONS_MANAGER", "BOOKKEEPER", "FIELD_LEAD",
               "FIELD_EMPLOYEE", "SYSTEM_ADMIN"]
OFFICE_READ: frozenset[Role] = frozenset({"OWNER", "OPERATIONS_MANAGER", "BOOKKEEPER"})
OFFICE_WRITE: frozenset[Role] = frozenset({"OPERATIONS_MANAGER"})
FIELD: frozenset[Role] = frozenset({"FIELD_LEAD", "FIELD_EMPLOYEE"})
ALL_ROLES = OFFICE_READ | FIELD | frozenset({"SYSTEM_ADMIN"})


@dataclass(frozen=True)
class Principal:
    subject_id: str
    roles: frozenset[Role]
    assigned_job_ids: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", self.subject_id):
            raise ValueError("subject must be an opaque non-PII identifier")
        if not self.roles or not self.roles <= ALL_ROLES:
            raise ValueError("at least one recognized role is required")


@dataclass(frozen=True)
class AuditEvent:
    occurred_at: datetime
    actor_id: str
    actor_roles: tuple[str, ...]
    request_id: str
    action: str
    resource_type: str
    resource_id: str
    outcome: Literal["AUTHORIZED", "DENIED", "SUCCEEDED"]


@dataclass(frozen=True)
class AuditActor:
    subject_id: str
    roles: tuple[str, ...]
    request_id: str


_current_actor: ContextVar[AuditActor | None] = ContextVar("tmo_audit_actor", default=None)


@contextmanager
def as_audit_actor(principal: Principal, request_id: str | None = None):
    """Bind a trusted actor only around one repository mutation."""
    actor = AuditActor(principal.subject_id, tuple(sorted(principal.roles)),
                       request_id or str(uuid4()))
    token = _current_actor.set(actor)
    try:
        yield actor
    finally:
        _current_actor.reset(token)


def current_audit_actor() -> AuditActor:
    actor = _current_actor.get()
    if actor is None:
        raise RuntimeError("PostgreSQL mutation requires a trusted audit actor")
    return actor


def safe_resource_id(identity: str) -> str:
    """Never persist arbitrary URL segments or user text as audit record IDs."""
    if not identity:
        return ""
    try:
        return str(UUID(identity))
    except (ValueError, TypeError, AttributeError):
        return "invalid-id"


class AuditSink(Protocol):
    def append(self, event: AuditEvent) -> None: ...


class MemoryAuditSink:
    """Thread-safe synthetic evidence, lost on restart; never a production audit log."""

    def __init__(self) -> None:
        self._events: list[AuditEvent] = []
        self._lock = Lock()

    def append(self, event: AuditEvent) -> None:
        with self._lock:
            self._events.append(event)

    @property
    def events(self) -> tuple[AuditEvent, ...]:
        with self._lock:
            return tuple(self._events)


PrincipalResolver = Callable[[Request], Principal | None]


class Authorization:
    def __init__(self, store: FoundationStore, resolver: PrincipalResolver,
                 audit: AuditSink) -> None:
        self.store, self.resolver, self.audit = store, resolver, audit

    def principal(self, request: Request) -> Principal:
        if not hasattr(request.state, "tmo_audit_request_id"):
            request.state.tmo_audit_request_id = str(uuid4())
        if hasattr(request.state, "tmo_principal"):
            return request.state.tmo_principal
        principal = self.resolver(request)
        if principal is None:
            self._append("anonymous", (), request.state.tmo_audit_request_id,
                         "identity", "session", "", "DENIED")
            raise HTTPException(status_code=401, detail="individual identity required")
        request.state.tmo_principal = principal
        return principal

    def _append(self, actor: str, roles: tuple[str, ...], request_id: str,
                action: str, kind: str, identity: str,
                outcome: Literal["AUTHORIZED", "DENIED", "SUCCEEDED"]) -> None:
        # Deliberately omit names, addresses, email, request bodies and prices.
        self.audit.append(AuditEvent(datetime.now(timezone.utc), actor, roles,
                                     request_id, action, kind,
                                     safe_resource_id(identity), outcome))

    def check(self, request: Request, action: str, kind: str, identity: str,
              permitted: bool, *, conceal: bool = False) -> Principal:
        principal = self.principal(request)
        self._append(principal.subject_id, tuple(sorted(principal.roles)),
                     request.state.tmo_audit_request_id, action, kind, identity,
                     "AUTHORIZED" if permitted else "DENIED")
        if not permitted:
            raise HTTPException(status_code=404 if conceal else 403,
                                detail="record not found" if conceal else "action forbidden")
        return principal

    def succeeded(self, principal: Principal, request: Request, action: str,
                  kind: str, identity: str) -> None:
        if getattr(self.store, "transactional_audit", False):
            return  # PostgreSQL stored the only success event in the data transaction.
        self._append(principal.subject_id, tuple(sorted(principal.roles)),
                     request.state.tmo_audit_request_id, action, kind,
                     identity, "SUCCEEDED")

    @staticmethod
    def office_read(principal: Principal) -> bool:
        return bool(principal.roles & OFFICE_READ)

    @staticmethod
    def office_write(principal: Principal) -> bool:
        return bool(principal.roles & OFFICE_WRITE)

    @staticmethod
    def field(principal: Principal) -> bool:
        return bool(principal.roles & FIELD)

    def visible_jobs(self, principal: Principal) -> list[Job]:
        if self.office_read(principal):
            return self.store.list_jobs()
        if self.field(principal):
            return self.store.list_jobs_by_ids(principal.assigned_job_ids)
        return []

    @staticmethod
    def field_job_view(job: Job) -> dict[str, str | int]:
        """An explicit field allowlist; scope_summary is unclassified office text."""
        return {"id": job.id, "number": job.number, "customer_id": job.customer_id,
                "property_id": job.property_id, "category": job.category,
                "status": job.status, "version": job.version}

    def customer_visible(self, principal: Principal, customer_id: str) -> bool:
        return self.office_read(principal) or any(
            job.customer_id == customer_id for job in self.visible_jobs(principal))

    def property_visible(self, principal: Principal, property_id: str) -> bool:
        return self.office_read(principal) or any(
            job.property_id == property_id for job in self.visible_jobs(principal))

    def job_visible(self, principal: Principal, job_id: str) -> bool:
        return self.office_read(principal) or (self.field(principal)
                and job_id in principal.assigned_job_ids)
