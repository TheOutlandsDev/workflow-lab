# OUTLANDS Workflow Lab diagrams

These are logical source diagrams for a local synthetic learning candidate. They describe implemented source paths, not fresh runtime acceptance or production readiness. Fresh results belong in the edition's validation receipt. There is no real network topology, equipment scale or private data in these drawings.

| Diagram | Editable source | Original vector drawing |
|---|---|---|
| Storage modes and boundaries | [Mermaid](system-architecture.mmd) | [SVG](system-architecture.svg) |
| PostgreSQL record chain | [Mermaid](data-model.mmd) | [SVG](data-model.svg) |
| Save / conflict / reopen | [Mermaid](save-reopen-conflict.mmd) | [SVG](save-reopen-conflict.svg) |

The Mermaid and SVG files are independently editable descriptions of the same selected source behavior; SVG is authored directly for readable placement, rather than a screenshot of a renderer. Arrow geometry is conceptual.

The default `SyntheticFoundation` adapter is volatile. The explicit database preview constructs the psycopg repository around a disposable PostgreSQL socket. Application queries use psycopg connection contexts and SQL statements. SQLAlchemy is used by Alembic migration tooling, not as the application repository ORM. The adapter does not fall back automatically. A restart/reopen demonstration requires keeping that disposable database while replacing the API process.

The trusted synthetic principal and role checks are source seams, not production authentication. Real login is proposed work and is not connected in the diagram. Approval, submission and document issue remain blocked. Displayed amounts are fictional assumptions; tax is undetermined and policy is unconfirmed. The generic service label retains the legacy `BOILER` wire identifier for compatibility, not a company-specific workflow.

The ERD abbreviates columns and groups policy fields. Source of truth: `db/alembic/versions/0001_synthetic_foundation.py` and `0002_synthetic_audit.py`. Customer email and phone are unique when present. Property ownership is enforced by the composite job foreign key. The current-revision pointer must point within its estimate and is initially deferred. Revision numbers and line positions have their documented uniqueness boundaries. Audit resource IDs are polymorphic metadata, not foreign keys. Migration 0002 has guards for UPDATE/DELETE and TRUNCATE. The disposable test context is the database owner/superuser, not a restricted application role; no restricted-role acceptance is established. A privileged administrator can alter schema or triggers, which remains outside this boundary.

Successful PostgreSQL mutations and their SUCCEEDED audit event share the data transaction. Authorization and denial events are separate audit writes. A failed save keeps dirty local inputs and clears old calculation output. HTTP 409 offers explicit discard/reload; no silent overwrite or automatic retry is shown. A save may succeed before a later calculation fails, so UI messages distinguish these outcomes.

The reopen sequence is abbreviated: the UI reads the selected job, customer, property and estimate list, then the estimate's current-revision snapshot. Calculation is a separate version-checked request when a policy exists. The diagram does not show the database returning directly to the browser.

Relevant code: `apps/web/src/App.tsx`, `apps/api/tmo_api/main.py`, `security.py`, `postgres_repository.py`, `db_preview.py`, and `packages/domain/tmo_domain`. No external font, image, account or provider is required to inspect the SVG files.
