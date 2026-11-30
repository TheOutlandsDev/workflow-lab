OUTLANDS // BEYOND THE WALL

# Workflow Lab validation

## Seeded release replay

The [frozen job](METHODS.md) passed on Linux with CPython 3.12.7 and PostgreSQL 14.24. After the first API process stopped, a second process reopened the saved revision. Its pre-tax estimate was 146.67. A stale edit returned HTTP 409 and left the saved estimate unchanged. The [observed result](docs/seeded-workflow-result.json) matched the independent expectations.

## Retained validation of the technical baseline

Recorded stage: **LOCAL REVIEW CANDIDATE — NOT UPLOADED.** These retained results apply to the original 35-file program set, whose manifest SHA-256 was `0b6aee961223fb97bf1c0688fbb34cb8e8dda32cfae5914b60a3ec2a0514821e`. The current dependency-remediation edition changes three dependency inputs and adds a pip bootstrap; that edition had a 36-file program checksum set. This records the earlier technical review, not the current licensing or GitHub publication state; see PUBLICATION-NOTES.md. The default memory preview and the disposable PostgreSQL preview are different modes.

| Check | Fresh result | Scope |
| --- | --- | --- |
| Python unittest / ASGI | **33 passed**, zero failures/errors/skips | Five API methods, five authorization methods, seventeen domain/workflow methods and six harness-safety methods |
| React/Vitest fixtures | **8 passed**, zero failures/skips | Controlled UI responses; six adapted cases plus two 409/503 failure cases |
| TypeScript and Vite | **PASS** | Selected frontend compiles and builds with the recorded existing dependency closure |
| Memory API HTTP smoke | **PASS** | Candidate-owned loopback API creates the fictional record chain, calculates 146.67 and keeps issue/submit blocked |
| Disposable PostgreSQL | **PASS** | Upgrade/downgrade, constraints, API restart/reopen, rollback, snapshots, audit and synthetic restore |
| Connected Chrome | **PASS** | Actual React → API → PostgreSQL flow, revision copy, reopening, failure/conflict/reload, navigation and unavailable state |
| Test containment | **PASS within reviewed scope** | Private temporary cluster; TCP-disabled PostgreSQL; candidate-owned loopback APIs/UI; fresh Chrome profiles with sandbox enabled; owned-resource cleanup |

Reruns are not additional unique tests. Grouped SQL assertions and browser phases are not added to the framework-method totals. The [machine-readable summary](docs/validation-results.json) includes the program-set hash and selected public-safe observations.

## Database and browser observations

Twelve invalid numeric policies were rejected by SQL constraints, including negative, out-of-range and NaN values. Audit TRUNCATE was rejected both before and after synthetic audit rows existed. The harness uses the disposable database owner/superuser; it does not establish a restricted production application role.

A second API process reopened the same stored revision and Decimal draft. Controlled failures left the expected values and success-audit population unchanged. Concurrent edits and revision copies did not mix committed versions. A separate disposable database restored seven table populations, binary data, the Decimal row, audit rows and sequence states. The cluster was then removed. This is a synthetic application-level restore exercise, not production recovery acceptance.

The browser clicked through real UI controls, retained unsaved input after an injected save failure, showed explicit reload after a conflict, switched estimates without stale worksheet state, and displayed API unavailability without false selection/success. The reopened estimate was revision 2 with stored cost `100.0000`.

The emulated mobile viewport was 390 CSS pixels wide and the document width remained 390. The worksheet appeared before context panels, all four context bodies were visible, and narrow tables had focusable horizontal scrolling. This is headless emulation, not a physical-phone test.

## Corrections verified during preparation

The candidate corrects caller-dependent Decimal validation, uneven contact/metadata bounds, unlocked filtered memory reads, SQL policy bounds, audit truncation and incomplete OpenAPI error metadata. The generated API snapshot covers seventeen operations across thirteen paths, both 422 error-body forms and applicable authorization/conflict descriptions. Successful response typing remains incomplete.

Initial integration attempts revealed three harness issues: a long Unix socket path, clicking before smooth scrolling settled, and immediate listener restart. Their receipts were retained privately. The corrected harness fails early for oversized paths, uses settled native pointer targets and safely reuses its own listener address without sharing an active listener. The complete connected rerun passed.

## Reproduction and limits

Fresh checks used Linux, CPython 3.10.12, Node 24.21.0 and PostgreSQL 14.24. Installed test dependencies were reused in an isolated working area; no fresh package installation, artifact-redownload integrity audit or vulnerability-advisory audit was performed. Version constraints and existing lock metadata were reviewed. Windows, macOS, physical devices and load behavior remain unverified.

The preview has a synthetic principal, no production account/session provider, no standing persistent deployment and no approved pricing/tax/issue workflow. The source's memory-only document prototype is not an implemented upload or persisted-document feature.

Review the [architecture](docs/architecture.md), [walkthrough](docs/walkthrough.md) and [test operations](docs/test-operations.md).

## Later continuous integration

The new [CI workflow](docs/ci.md) separately checks clean Python 3.12/Node 24 installation, the backend/UI suites and advisory services on GitHub-hosted runners. Its actual per-commit outcomes are GitHub checks, not retroactive changes to this retained local review. The 35-file application baseline was unchanged at CI introduction. The later remediation deliberately updates certifi to 2026.10.19, Vitest to 4.1.12 with its transitive lock, and the separately hash-pinned pip bootstrap to 26.2.2. Application/test implementations remain unchanged; no extra unique tests are invented by repeating them. Current install/test/audit acceptance must be read from the exact updated commit, without overwriting this historical record. The connected Chrome stage above remains a historical local result. The separately identified seeded replay uses two API processes and does not start a browser.
