"""Preview-only FastAPI adapter. Refuses startup without explicit synthetic mode."""
from __future__ import annotations

import os
from ipaddress import ip_address
from dataclasses import asdict, is_dataclass
from decimal import Decimal, InvalidOperation
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from tmo_domain.foundation import Conflict, FoundationStore, InvalidWorkflow, NotFound, SyntheticFoundation
from tmo_domain.pricing import EstimateLine, PricingError, PricingPolicy
from tmo_api.security import (Authorization, AuditSink, MemoryAuditSink,
                              Principal, PrincipalResolver, as_audit_actor)


def _as_json(value):
    if isinstance(value, Decimal):
        return str(value)
    if is_dataclass(value):
        return _as_json(asdict(value))
    if isinstance(value, dict):
        return {key: _as_json(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_as_json(item) for item in value]
    return value


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ErrorDetail(BaseModel):
    detail: str


class ValidationIssue(BaseModel):
    # FastAPI/Pydantic may include input/context fields as well as these keys.
    model_config = ConfigDict(extra="allow")
    loc: list[str | int]
    msg: str
    type: str


class ValidationErrorDetail(BaseModel):
    detail: str | list[ValidationIssue]


def error_responses(*statuses: int) -> dict:
    """Describe existing error bodies; this does not add HTTP authentication."""
    descriptions = {
        401: "The application-supplied principal is absent; no HTTP login is provided.",
        403: "The loopback boundary or synthetic role policy denied this request.",
        404: "The record is absent or concealed by the synthetic visibility policy.",
        409: "A duplicate candidate or stale/superseded revision conflicts with this request.",
        422: "Request validation returns a detail list; workflow/decimal validation returns a detail string.",
    }
    return {status: {"model": ValidationErrorDetail if status == 422 else ErrorDetail,
                     "description": descriptions[status]} for status in statuses}


class CustomerIn(StrictInput):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(default="", max_length=254)
    phone: str = Field(default="", max_length=40)


class PropertyIn(StrictInput):
    address: str = Field(min_length=1, max_length=300)


class JobIn(StrictInput):
    customer_id: str = Field(min_length=1, max_length=64)
    property_id: str = Field(min_length=1, max_length=64)
    category: Literal["HVAC", "PLUMBING", "BOILER", "MECHANICAL"]
    scope_summary: str = Field(min_length=1, max_length=500)


class LineIn(StrictInput):
    category: Literal["LABOR", "MATERIAL", "EQUIPMENT", "SUBCONTRACT", "PERMIT", "OTHER"]
    description: str = Field(min_length=1, max_length=500)
    quantity: str = Field(max_length=40)
    unit_cost: str = Field(max_length=40)
    labor_base_rate: str | None = Field(default=None, max_length=40)
    labor_burden_amount: str | None = Field(default=None, max_length=40)
    source_note: str = Field(default="", max_length=500)

    @field_validator("quantity", "unit_cost", "labor_base_rate", "labor_burden_amount", mode="before")
    @classmethod
    def decimal_strings_only(cls, value):
        if value is not None and not isinstance(value, str):
            raise ValueError("decimal values must be JSON strings")
        return value

    def to_domain(self) -> EstimateLine:
        return EstimateLine(
            category=self.category, description=self.description,
            quantity=Decimal(self.quantity), unit_cost=Decimal(self.unit_cost),
            labor_base_rate=Decimal(self.labor_base_rate) if self.labor_base_rate is not None else None,
            labor_burden_amount=Decimal(self.labor_burden_amount) if self.labor_burden_amount is not None else None,
            source_note=self.source_note,
        )


class PolicyIn(StrictInput):
    version: str = Field(min_length=1, max_length=80)
    method: Literal["MARKUP", "TARGET_GROSS_MARGIN"]
    rate: str = Field(max_length=40)
    contingency_rate: str = Field(max_length=40)
    overhead_rate: str = Field(max_length=40)

    @field_validator("rate", "contingency_rate", "overhead_rate", mode="before")
    @classmethod
    def decimal_strings_only(cls, value):
        if not isinstance(value, str):
            raise ValueError("decimal values must be JSON strings")
        return value

    def to_domain(self) -> PricingPolicy:
        return PricingPolicy(
            version=self.version, method=self.method, rate=Decimal(self.rate),
            contingency_rate=Decimal(self.contingency_rate),
            overhead_rate=Decimal(self.overhead_rate),
            tax_mode="UNDETERMINED",
            confirmed=False,  # Never let a preview request claim business approval.
        )


class DraftIn(StrictInput):
    version: int = Field(ge=1)
    scope: str = Field(min_length=1, max_length=3000)
    lines: list[LineIn] = Field(default_factory=list, max_length=200)
    policy: PolicyIn | None = None


class NewRevisionIn(StrictInput):
    expected_revision_id: str = Field(min_length=1, max_length=64)
    expected_version: int = Field(ge=1)


def create_app(store: FoundationStore | None = None,
               principal_resolver: PrincipalResolver | None = None,
               audit_sink: AuditSink | None = None) -> FastAPI:
    if os.getenv("TMO_SYNTHETIC_PREVIEW") != "1":
        raise RuntimeError("Workflow Lab API is disabled; set TMO_SYNTHETIC_PREVIEW=1 for synthetic data")
    if os.getenv("DATABASE_URL") or os.getenv("TMO_QBO_CONNECTION"):
        raise RuntimeError("Synthetic preview must not receive database or QBO configuration")
    store = store if store is not None else SyntheticFoundation()
    app = FastAPI(title="OUTLANDS Workflow Lab synthetic preview", version="0.1.0")
    # The single local operator keeps the existing attended loopback preview usable.
    # It is explicitly not individual authentication or a deployable fallback.
    resolver = principal_resolver or (lambda _request: Principal(
        "synthetic-local-operator", frozenset({"OPERATIONS_MANAGER"})))
    if getattr(store, "transactional_audit", False) and audit_sink is not None \
            and audit_sink is not getattr(store, "audit_sink", None):
        raise RuntimeError("persistent preview cannot override the repository audit sink")
    audit = audit_sink if audit_sink is not None else getattr(store, "audit_sink", MemoryAuditSink())
    access = Authorization(store, resolver, audit)
    app.state.audit_sink = audit

    @app.middleware("http")
    async def loopback_only(request: Request, call_next):
        try:
            local_client = request.client is not None and ip_address(request.client.host).is_loopback
        except ValueError:
            local_client = False
        if not local_client:
            return JSONResponse(status_code=403, content={"detail": "synthetic preview is loopback-only"})
        return await call_next(request)

    @app.exception_handler(NotFound)
    async def not_found(_request, exc: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(Conflict)
    async def conflict(_request, exc: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    async def invalid(_request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    app.add_exception_handler(InvalidWorkflow, invalid)
    app.add_exception_handler(PricingError, invalid)

    @app.get("/api/v1/meta", responses=error_responses(403))
    async def meta():
        return {
            "mode": "SYNTHETIC_PERSISTENT_PREVIEW" if store.persistent else "SYNTHETIC_VOLATILE_PREVIEW",
            "persistence": store.persistent,
            "auth_enabled": False,
            "authorization_boundary": "SYNTHETIC_TRUSTED_RESOLVER",
            "audit_persistent": bool(getattr(store, "transactional_audit", False)
                                     and audit is getattr(store, "audit_sink", None)),
            "final_approval_enabled": False,
            "customer_release_enabled": False,
            "qbo_enabled": False,
        }

    @app.post("/api/v1/customers", status_code=201,
              responses=error_responses(401, 403, 409, 422))
    async def create_customer(body: CustomerIn, request: Request):
        principal = access.principal(request)
        access.check(request, "customer.create", "customer", "", access.office_write(principal))
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            item = store.create_customer(body.name, body.email, body.phone)
        access.succeeded(principal, request, "customer.create", "customer", item.id)
        return _as_json(item)

    @app.get("/api/v1/customers", responses=error_responses(401, 403))
    async def list_customers(request: Request):
        principal = access.principal(request)
        access.check(request, "customer.list", "customer", "", access.office_read(principal) or access.field(principal))
        customers = store.list_customers()
        if not access.office_read(principal):
            visible_ids = {job.customer_id for job in access.visible_jobs(principal)}
            customers = [item for item in customers if item.id in visible_ids]
        return _as_json(customers)

    @app.get("/api/v1/customers/duplicate-candidates",
             responses=error_responses(401, 403, 422))
    async def duplicate_candidates(request: Request,
                             name: str = Query(default="", max_length=200),
                             email: str = Query(default="", max_length=254),
                             phone: str = Query(default="", max_length=40)):
        principal = access.principal(request)
        access.check(request, "customer.search_duplicates", "customer", "", access.office_read(principal))
        return _as_json(store.duplicate_candidates(name, email, phone))

    @app.get("/api/v1/customers/{customer_id}",
             responses=error_responses(401, 403, 404))
    async def get_customer(customer_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "customer.read", "customer", customer_id,
                     access.customer_visible(principal, customer_id), conceal=True)
        return _as_json(store.get_customer(customer_id))

    @app.post("/api/v1/customers/{customer_id}/properties", status_code=201,
              responses=error_responses(401, 403, 404, 409, 422))
    async def add_property(customer_id: str, body: PropertyIn, request: Request):
        principal = access.principal(request)
        access.check(request, "property.create", "customer", customer_id, access.office_write(principal))
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            item = store.add_property(customer_id, body.address)
        access.succeeded(principal, request, "property.create", "property", item.id)
        return _as_json(item)

    @app.get("/api/v1/customers/{customer_id}/properties",
             responses=error_responses(401, 403, 404))
    async def list_properties(customer_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "property.list", "customer", customer_id,
                     access.customer_visible(principal, customer_id), conceal=True)
        properties = store.list_properties(customer_id)
        if not access.office_read(principal):
            visible_ids = {job.property_id for job in access.visible_jobs(principal)}
            properties = [item for item in properties if item.id in visible_ids]
        return _as_json(properties)

    @app.get("/api/v1/properties/{property_id}",
             responses=error_responses(401, 403, 404))
    async def get_property(property_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "property.read", "property", property_id,
                     access.property_visible(principal, property_id), conceal=True)
        return _as_json(store.get_property(property_id))

    @app.post("/api/v1/jobs", status_code=201,
              responses=error_responses(401, 403, 404, 422))
    async def create_job(body: JobIn, request: Request):
        principal = access.principal(request)
        access.check(request, "job.create", "job", "", access.office_write(principal))
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            item = store.create_job(body.customer_id, body.property_id,
                                    body.category, body.scope_summary)
        access.succeeded(principal, request, "job.create", "job", item.id)
        return _as_json(item)

    @app.get("/api/v1/jobs", responses=error_responses(401, 403))
    async def list_jobs(request: Request):
        principal = access.principal(request)
        access.check(request, "job.list", "job", "", access.office_read(principal) or access.field(principal))
        jobs = access.visible_jobs(principal)
        return _as_json(jobs if access.office_read(principal)
                        else [access.field_job_view(job) for job in jobs])

    @app.get("/api/v1/jobs/{job_id}", responses=error_responses(401, 403, 404))
    async def get_job(job_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "job.read", "job", job_id,
                     access.job_visible(principal, job_id), conceal=True)
        job = store.get_job(job_id)
        return _as_json(job if access.office_read(principal)
                        else access.field_job_view(job))

    @app.post("/api/v1/jobs/{job_id}/estimates", status_code=201,
              responses=error_responses(401, 403, 404))
    async def create_estimate(job_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "estimate.create", "job", job_id, access.office_write(principal))
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            estimate, revision = store.create_estimate(job_id)
        access.succeeded(principal, request, "estimate.create", "estimate", estimate.id)
        return {"estimate": _as_json(estimate), "revision": _as_json(revision)}

    @app.get("/api/v1/jobs/{job_id}/estimates",
             responses=error_responses(401, 403, 404))
    async def list_estimates(job_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "estimate.list", "job", job_id,
                     access.office_read(principal), conceal=True)
        return _as_json(store.list_estimates(job_id))

    @app.get("/api/v1/estimates/{estimate_id}",
             responses=error_responses(401, 403, 404))
    async def get_estimate(estimate_id: str, request: Request):
        principal = access.principal(request)
        access.check(request, "estimate.read", "estimate", estimate_id,
                     access.office_read(principal), conceal=True)
        item, revision = store.get_estimate_snapshot(estimate_id)
        return {"estimate": _as_json(item),
                "current_revision": _as_json(revision)}

    @app.patch("/api/v1/estimate-revisions/{revision_id}",
               responses=error_responses(401, 403, 404, 409, 422))
    async def update_revision(revision_id: str, body: DraftIn, request: Request):
        principal = access.principal(request)
        access.check(request, "estimate.edit", "revision", revision_id,
                     access.office_write(principal), conceal=True)
        try:
            lines = tuple(line.to_domain() for line in body.lines)
            policy = body.policy.to_domain() if body.policy else None
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise HTTPException(status_code=422, detail="invalid decimal input") from exc
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            item = store.update_draft(revision_id, body.version, body.scope, lines, policy)
        access.succeeded(principal, request, "estimate.edit", "revision", item.id)
        return _as_json(item)

    @app.post("/api/v1/estimates/{estimate_id}/revisions", status_code=201,
              responses=error_responses(401, 403, 404, 409, 422))
    async def new_revision(estimate_id: str, body: NewRevisionIn, request: Request):
        principal = access.principal(request)
        access.check(request, "estimate.copy", "estimate", estimate_id,
                     access.office_write(principal), conceal=True)
        with as_audit_actor(principal, request.state.tmo_audit_request_id):
            item = store.new_revision(estimate_id, body.expected_revision_id,
                                      body.expected_version)
        access.succeeded(principal, request, "estimate.copy", "revision", item.id)
        return _as_json(item)

    @app.post("/api/v1/estimate-revisions/{revision_id}/calculate",
              responses=error_responses(401, 403, 404, 409, 422))
    async def calculate_revision(revision_id: str, request: Request,
                                 expected_version: int | None = Query(default=None, ge=1)):
        principal = access.principal(request)
        access.check(request, "estimate.calculate", "revision", revision_id,
                     access.office_read(principal), conceal=True)
        return store.calculate(revision_id, expected_version).as_json()

    return app


app = create_app()
