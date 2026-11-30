OUTLANDS // BEYOND THE WALL

# Architecture and engineering decisions

The application implements one bounded workflow: fictional customer → service property → job → estimate → revision → line items. React sends same-origin API requests. FastAPI validates their shape and asks an authorization seam for a trusted principal. Domain rules produce the workflow and calculation results; the selected repository decides whether records live in memory or the disposable database.

![System architecture](diagrams/system-architecture.svg)

## Separate responsibilities

The UI owns interaction state, not trusted identity. A saved indicator appears only after a successful response. Edits clear stale calculations. Conflicts preserve the worksheet and require an explicit reload. Context changes ask before discarding unsaved work.

The API rejects unknown fields, invalid decimal strings and unsupported transitions. A source-level principal provider is replaceable by a future verified identity adapter. The attended preview currently supplies one synthetic operator; it is not a login system. Field-only reads return an explicit projection rather than the unrestricted cost/scope representation.

The domain computes with a fixed Decimal context and validates bounded decimal-string inputs. It distinguishes target gross margin from markup and reconciles rounded components. No approved company policy is embedded. Policies remain unconfirmed, tax remains undetermined and `can_submit_or_issue` remains false.

## API schema coverage

The generated [OpenAPI snapshot](api.openapi.json) describes 17 operations across 13 paths, their request/query shapes and shared error responses. The 422 model covers both validation-item arrays and domain-error strings; authorization/conflict descriptions are explicit. There is no invented authentication scheme. Successful response bodies do not yet have complete typed response models, so this is not a fully typed client-generation contract. The contract tests and source remain necessary companions.

## Data and consistency

![Relational data model](diagrams/data-model.svg)

The database preview contains seven tables: customers, properties, jobs, estimates, estimate revisions, estimate line items and audit events. Two sequences generate synthetic job and estimate numbers. Ownership and current-revision relationships use relational constraints. The repository copies revisions and enforces optimistic versions in its workflow.

Composite reads use a transaction snapshot so concurrent edits do not mix versions. A failed write rolls back both the domain operation and its associated success audit event. Audit triggers reject row edits/deletes and truncation. The disposable harness uses its database owner; it does not establish a separate least-privilege application role. An owner/admin who can alter schema or triggers is outside that guard.

The domain also retains a memory-only document metadata prototype. It has no HTTP upload/issue route or PostgreSQL table in this export; the diagrams do not depict a document service.

## Save and reopen

![Save, conflict and reopen sequence](diagrams/save-reopen-conflict.svg)

The persistence check creates records through the API, stops that process and opens the same records through a second process against the still-running disposable database. The final cleanup deletes the cluster. This proves the tested restart/reopen path, not long-term durability or production backup acceptance.

## Why these choices

| Decision | Reason | Tradeoff |
| --- | --- | --- |
| Decimal strings | Avoid binary-float input ambiguity and make scale explicit | Clients must submit strings and handle validation |
| Optimistic versions | Reject stale writes without silently losing another edit | The UI needs a clear reload/conflict path |
| Separate memory and database adapters | Teach domain behavior independently of persistence | Mode labels and acceptance evidence must stay distinct |
| Private disposable database | Exercise real SQL behavior without touching a shared service | The demo is temporary and requires local PostgreSQL tools |
| Synthetic principal seam | Test policy decisions without importing accounts | No production authentication or account lifecycle is supplied |
| Blocked issue/submit | Keep a learning preview from implying business approval | The workflow intentionally ends at a draft |

Editable Mermaid sources sit beside each SVG. Diagrams describe the implemented candidate and its explicit boundaries; proposed identity or deployment work is not drawn as accepted infrastructure.
