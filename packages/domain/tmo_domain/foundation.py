"""In-memory synthetic workflow service; never a production record store."""
from __future__ import annotations

from dataclasses import dataclass, replace
from threading import RLock
from typing import Protocol
from uuid import uuid4

from .pricing import DraftCalculation, EstimateLine, PricingPolicy, calculate_draft


class NotFound(ValueError):
    pass


class Conflict(ValueError):
    pass


class InvalidWorkflow(ValueError):
    pass


def required_text(value: str, name: str, maximum: int = 500) -> str:
    result = value.strip()
    if not result or len(result) > maximum:
        raise InvalidWorkflow(f"{name} required ({maximum} characters maximum)")
    return result


@dataclass(frozen=True)
class Customer:
    id: str
    name: str
    email: str
    phone: str
    version: int = 1


@dataclass(frozen=True)
class Property:
    id: str
    customer_id: str
    address: str
    version: int = 1


@dataclass(frozen=True)
class Job:
    id: str
    number: str
    customer_id: str
    property_id: str
    category: str
    scope_summary: str
    status: str = "NEW_INQUIRY"
    version: int = 1


@dataclass(frozen=True)
class Estimate:
    id: str
    job_id: str
    number: str
    current_revision_id: str


@dataclass(frozen=True)
class EstimateRevision:
    id: str
    estimate_id: str
    revision_no: int
    scope: str
    lines: tuple[EstimateLine, ...]
    policy: PricingPolicy | None
    state: str = "DRAFT"
    version: int = 1


FIELD_DOCUMENT_KINDS = frozenset({"WORK_INSTRUCTIONS", "SERVICE_MANUAL"})
DOCUMENT_KINDS = FIELD_DOCUMENT_KINDS | {"FINANCIAL_ATTACHMENT"}


@dataclass(frozen=True)
class JobDocument:
    id: str
    job_id: str
    kind: str
    private_title: str
    private_text: str
    field_safe_title: str = ""
    field_safe_text: str = ""
    field_released: bool = False
    version: int = 1


def document_inputs(kind: str, private_title: str, private_text: str,
                    field_safe_title: str, field_safe_text: str,
                    field_released: bool) -> tuple[str, str, str, str, str]:
    """Separate office text from an explicitly released field-safe rendition."""
    if kind not in DOCUMENT_KINDS:
        raise InvalidWorkflow("unsupported document kind")
    private_title = required_text(private_title, "private document title", 200)
    private_text = required_text(private_text, "private document text", 3000)
    field_safe_title = field_safe_title.strip()
    field_safe_text = field_safe_text.strip()
    if len(field_safe_title) > 200 or len(field_safe_text) > 3000:
        raise InvalidWorkflow("field-safe document text too long")
    if kind == "FINANCIAL_ATTACHMENT" and (field_released or field_safe_title or field_safe_text):
        raise InvalidWorkflow("financial attachments are office-only")
    if field_released and (kind not in FIELD_DOCUMENT_KINDS or
                           not field_safe_title or not field_safe_text):
        raise InvalidWorkflow("field release requires a separate field-safe rendition")
    return kind, private_title, private_text, field_safe_title, field_safe_text


class SyntheticFoundation:
    """Volatile process-local data; no auth, file uploads, approval, or issue path."""

    persistent = False

    def __init__(self) -> None:
        self._lock = RLock()
        self.customers: dict[str, Customer] = {}
        self.properties: dict[str, Property] = {}
        self.jobs: dict[str, Job] = {}
        self.estimates: dict[str, Estimate] = {}
        self.revisions: dict[str, EstimateRevision] = {}
        self.documents: dict[str, JobDocument] = {}
        self._job_sequence = 0
        self._estimate_sequence = 0

    @staticmethod
    def _required(value: str, name: str, maximum: int = 500) -> str:
        return required_text(value, name, maximum)

    def create_customer(self, name: str, email: str = "", phone: str = "") -> Customer:
        name = self._required(name, "customer name", 200)
        email = email.strip().lower()
        phone = phone.strip()
        if len(email) > 254 or len(phone) > 40:
            raise InvalidWorkflow("customer contact exceeds supported length")
        with self._lock:
            candidates = [
                c.id for c in self.customers.values()
                if (email and c.email == email) or (phone and c.phone == phone)
            ]
            if candidates:
                raise Conflict("duplicate candidate: " + ",".join(candidates))
            item = Customer(str(uuid4()), name, email, phone)
            self.customers[item.id] = item
            return item

    def duplicate_candidates(self, name: str = "", email: str = "", phone: str = "") -> list[Customer]:
        """Advisory name matches; matching contact identifiers remain create conflicts."""
        name, email, phone = name.strip().casefold(), email.strip().lower(), phone.strip()
        with self._lock:
            return [c for c in self.customers.values()
                    if (name and c.name.casefold() == name)
                    or (email and c.email == email)
                    or (phone and c.phone == phone)]

    def add_property(self, customer_id: str, address: str) -> Property:
        address = self._required(address, "service address", 300)
        with self._lock:
            if customer_id not in self.customers:
                raise NotFound("customer")
            if any(p.customer_id == customer_id and p.address.casefold() == address.casefold()
                   for p in self.properties.values()):
                raise Conflict("duplicate property candidate")
            item = Property(str(uuid4()), customer_id, address)
            self.properties[item.id] = item
            return item

    def create_job(self, customer_id: str, property_id: str, category: str, scope_summary: str) -> Job:
        if category not in ("HVAC", "PLUMBING", "BOILER", "MECHANICAL"):
            raise InvalidWorkflow("unsupported job category")
        scope_summary = self._required(scope_summary, "job scope")
        with self._lock:
            if customer_id not in self.customers:
                raise NotFound("customer")
            prop = self.properties.get(property_id)
            if prop is None:
                raise NotFound("property")
            if prop.customer_id != customer_id:
                raise InvalidWorkflow("property_customer_mismatch")
            self._job_sequence += 1
            item = Job(str(uuid4()), f"SYN-J-{self._job_sequence:06d}",
                       customer_id, property_id, category, scope_summary)
            self.jobs[item.id] = item
            return item

    def create_estimate(self, job_id: str) -> tuple[Estimate, EstimateRevision]:
        with self._lock:
            if job_id not in self.jobs:
                raise NotFound("job")
            self._estimate_sequence += 1
            eid, rid = str(uuid4()), str(uuid4())
            item = Estimate(eid, job_id, f"SYN-E-{self._estimate_sequence:06d}", rid)
            revision = EstimateRevision(rid, eid, 1, "", (), None)
            self.estimates[eid] = item
            self.revisions[rid] = revision
            return item, revision

    def update_draft(self, revision_id: str, expected_version: int, scope: str,
                     lines: tuple[EstimateLine, ...], policy: PricingPolicy | None) -> EstimateRevision:
        scope = self._required(scope, "estimate scope", 3000)
        if len(lines) > 200:
            raise InvalidWorkflow("too many estimate lines")
        for line in lines:
            line.validate()
        if policy is not None:
            policy.validate()
            policy = replace(policy, confirmed=False, tax_mode="UNDETERMINED")
        with self._lock:
            prior = self.revisions.get(revision_id)
            if prior is None:
                raise NotFound("revision")
            if prior.state == "SUPERSEDED":
                raise Conflict("revision superseded by a newer draft")
            if prior.state != "DRAFT":
                raise InvalidWorkflow("revision is frozen")
            if prior.version != expected_version:
                raise Conflict("revision version conflict")
            updated = replace(prior, scope=scope, lines=lines, policy=policy, version=prior.version + 1)
            self.revisions[revision_id] = updated
            return updated

    def new_revision(self, estimate_id: str, expected_revision_id: str,
                     expected_version: int) -> EstimateRevision:
        with self._lock:
            estimate = self.estimates.get(estimate_id)
            if estimate is None:
                raise NotFound("estimate")
            if estimate.current_revision_id != expected_revision_id:
                raise Conflict("estimate revision conflict")
            old = self.revisions[expected_revision_id]
            if old.state != "DRAFT":
                raise InvalidWorkflow("only current draft can be copied in preview")
            if old.version != expected_version:
                raise Conflict("revision version conflict")
            self.revisions[old.id] = replace(old, state="SUPERSEDED", version=old.version + 1)
            new = replace(old, id=str(uuid4()), revision_no=old.revision_no + 1,
                          state="DRAFT", version=1)
            self.revisions[new.id] = new
            self.estimates[estimate_id] = replace(estimate, current_revision_id=new.id)
            return new

    def calculate(self, revision_id: str, expected_version: int | None = None) -> DraftCalculation:
        with self._lock:
            revision = self.revisions.get(revision_id)
            if revision is None:
                raise NotFound("revision")
            if expected_version is not None and revision.version != expected_version:
                raise Conflict("revision version conflict")
        if revision.policy is None:
            raise InvalidWorkflow("draft pricing policy required")
        return calculate_draft(revision.lines, revision.policy)

    def list_customers(self) -> list[Customer]:
        with self._lock:
            return list(self.customers.values())

    def list_properties(self, customer_id: str) -> list[Property]:
        with self._lock:
            if customer_id not in self.customers:
                raise NotFound("customer")
            return sorted((p for p in self.properties.values() if p.customer_id == customer_id),
                          key=lambda p: (p.address.casefold(), p.id))

    def list_jobs(self) -> list[Job]:
        with self._lock:
            return list(self.jobs.values())

    def list_jobs_by_ids(self, job_ids: frozenset[str]) -> list[Job]:
        """Return only assigned synthetic records for a trusted principal."""
        with self._lock:
            return [job for job in self.jobs.values() if job.id in job_ids]

    def add_document(self, job_id: str, kind: str, private_title: str,
                     private_text: str, field_safe_title: str = "",
                     field_safe_text: str = "", field_released: bool = False) -> JobDocument:
        values = document_inputs(kind, private_title, private_text,
                                 field_safe_title, field_safe_text, field_released)
        with self._lock:
            if job_id not in self.jobs:
                raise NotFound("job")
            document = JobDocument(str(uuid4()), job_id, *values, field_released)
            self.documents[document.id] = document
            return document

    def list_documents(self, job_id: str) -> list[JobDocument]:
        with self._lock:
            if job_id not in self.jobs:
                raise NotFound("job")
            return [doc for doc in self.documents.values() if doc.job_id == job_id]

    def get_document(self, document_id: str) -> JobDocument:
        try:
            return self.documents[document_id]
        except KeyError:
            raise NotFound("document") from None

    def get_customer(self, customer_id: str) -> Customer:
        try:
            return self.customers[customer_id]
        except KeyError:
            raise NotFound("customer") from None

    def get_property(self, property_id: str) -> Property:
        try:
            return self.properties[property_id]
        except KeyError:
            raise NotFound("property") from None

    def get_job(self, job_id: str) -> Job:
        try:
            return self.jobs[job_id]
        except KeyError:
            raise NotFound("job") from None

    def get_estimate(self, estimate_id: str) -> Estimate:
        try:
            return self.estimates[estimate_id]
        except KeyError:
            raise NotFound("estimate") from None

    def list_estimates(self, job_id: str) -> list[Estimate]:
        with self._lock:
            if job_id not in self.jobs:
                raise NotFound("job")
            return sorted((item for item in self.estimates.values() if item.job_id == job_id),
                          key=lambda item: (item.number, item.id))

    def get_estimate_snapshot(self, estimate_id: str) -> tuple[Estimate, EstimateRevision]:
        with self._lock:
            estimate = self.get_estimate(estimate_id)
            return estimate, self.get_revision(estimate.current_revision_id)

    def get_revision(self, revision_id: str) -> EstimateRevision:
        try:
            return self.revisions[revision_id]
        except KeyError:
            raise NotFound("revision") from None


class FoundationStore(Protocol):
    """The preview API's storage boundary; implementations return domain records."""

    persistent: bool

    def create_customer(self, name: str, email: str = "", phone: str = "") -> Customer: ...
    def duplicate_candidates(self, name: str = "", email: str = "",
                             phone: str = "") -> list[Customer]: ...
    def list_customers(self) -> list[Customer]: ...
    def get_customer(self, customer_id: str) -> Customer: ...
    def add_property(self, customer_id: str, address: str) -> Property: ...
    def list_properties(self, customer_id: str) -> list[Property]: ...
    def get_property(self, property_id: str) -> Property: ...
    def create_job(self, customer_id: str, property_id: str, category: str,
                   scope_summary: str) -> Job: ...
    def list_jobs(self) -> list[Job]: ...
    def list_jobs_by_ids(self, job_ids: frozenset[str]) -> list[Job]: ...
    def add_document(self, job_id: str, kind: str, private_title: str,
                     private_text: str, field_safe_title: str = "",
                     field_safe_text: str = "", field_released: bool = False) -> JobDocument: ...
    def list_documents(self, job_id: str) -> list[JobDocument]: ...
    def get_document(self, document_id: str) -> JobDocument: ...
    def get_job(self, job_id: str) -> Job: ...
    def create_estimate(self, job_id: str) -> tuple[Estimate, EstimateRevision]: ...
    def get_estimate(self, estimate_id: str) -> Estimate: ...
    def list_estimates(self, job_id: str) -> list[Estimate]: ...
    def get_estimate_snapshot(self, estimate_id: str) -> tuple[Estimate, EstimateRevision]: ...
    def get_revision(self, revision_id: str) -> EstimateRevision: ...
    def update_draft(self, revision_id: str, expected_version: int, scope: str,
                     lines: tuple[EstimateLine, ...],
                     policy: PricingPolicy | None) -> EstimateRevision: ...
    def new_revision(self, estimate_id: str, expected_revision_id: str,
                     expected_version: int) -> EstimateRevision: ...
    def calculate(self, revision_id: str, expected_version: int | None = None) -> DraftCalculation: ...
