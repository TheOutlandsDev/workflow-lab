<p align="center"><img src="assets/outlands-banner.svg" alt="OUTLANDS Workflow Lab — synthetic learning lab" width="100%"></p>

# OUTLANDS Workflow Lab

A synthetic full-stack learning application for following a record from a React interface through an API, domain rules and a relational database. Create a fictional customer and service property, open a sample job, save a draft estimate, copy a revision and inspect what happens when a save fails or another edit wins.

**Synthetic learning candidate.** All examples are fictional. The preview has a synthetic principal, not production authentication. Submission, proposal issue and external integrations remain unavailable.

## What you can learn

- React and TypeScript state for saved, unsaved, failed and conflicting edits.
- FastAPI request validation and explicit authorization decisions.
- Decimal-string inputs, separate markup/margin formulas and reproducible rounding.
- PostgreSQL transactions, SQLAlchemy-backed Alembic migrations and relational constraints.
- Browser → API → PostgreSQL checks, including a second API process reopening saved data.
- Failure evidence that distinguishes a passing fixture from a connected application check.

## Review the technical baseline

Recorded technical checks passed: **33 backend/safety methods**, **8 UI fixture cases**, TypeScript/Vite build, a native loopback API flow, and the connected Chrome → API → disposable PostgreSQL checks. The browser reopened a saved revision through a second API process and exercised failures, conflicts, navigation and unavailability.

Read the [seeded workflow methods](METHODS.md), [validation and limits](VALIDATION.md), and [engineering notes](docs/engineering-notes.md). Three editable diagram pairs accompany the source.

## Choose the right mode

| Mode | Purpose | Persistence |
| --- | --- | --- |
| Volatile preview | Explore the UI and API with fictional records | Process memory; records disappear when the API stops |
| Disposable PostgreSQL test | Exercise migrations, transactions, restart/reopen, constraints and synthetic restore | Persists across API processes inside that test; the cluster is removed on exit |
| UI fixture tests | Exercise interface state with controlled responses | Mock responses only |

There is no standing persistent deployment in this package. Do not proxy the preview or enter real customer, company or personal data.

## Set up a development environment

The historical connected review used Linux, CPython 3.10.12, Node 24.21.0 and PostgreSQL 14 tooling. Current CI targets Python 3.12 and Node 24.21.0; use those runtimes for the updated dependency set. Python 3.10 is end of life. Other OS/runtime combinations remain unverified. Supply your own local PostgreSQL tools for the optional database checks.

The following commands install dependencies in a new checkout when you choose to run them. No dependency installation occurs automatically:

```sh
python3 -m venv .venv
.venv/bin/python -m pip --isolated install --no-cache-dir --only-binary=:all: --require-hashes -r tools/ci-bootstrap-requirements.txt
.venv/bin/python -m pip install -r apps/api/requirements-test-lock.txt
cd apps/web
npm ci --ignore-scripts
cd ../..
.venv/bin/python tools/check.py --web
```

The Python application file pins the reviewed dependency closure with certifi 2026.10.19; it has no application artifact hashes. The separate bootstrap file pins the pip 26.2.2 wheel by SHA-256 before other Python dependency downloads. The npm lock retains resolved registry URLs and integrity fields. The original review did not check a fresh install or current advisories. The new [CI checks](docs/ci.md) perform those bounded checks on hosted runners; inspect the result for the exact commit. See [dependencies](docs/dependencies.md).

## Open the volatile synthetic preview

From the project root, start the API in one terminal:

```sh
TMO_SYNTHETIC_PREVIEW=1 PYTHONPATH=apps/api:packages/domain \
  .venv/bin/python -m uvicorn tmo_api.main:app --host 127.0.0.1 --port 8000
```

Start the UI in a second terminal:

```sh
cd apps/web
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open **http://127.0.0.1:5173** on the same machine. Stop both terminals with Ctrl-C. Do not reuse an occupied port. The UI proxy targets this loopback API only; serving built HTML by itself does not provide a backend.

The `tmo_api`/`tmo_domain` package names, `TMO_SYNTHETIC_*` variables and some enum identifiers are retained compatibility details. They do not connect to a business system. The UI shows neutral OUTLANDS labels.

## Demonstrate persistence and failure handling

For the frozen fictional job, run the [seeded replay](METHODS.md) to check the 146.67 estimate, reopening through a second API process and rejection of a stale edit. Read [the walkthrough](docs/walkthrough.md), [the architecture](docs/architecture.md) and [validation](VALIDATION.md). For the broader database checks, run:

```sh
PYTHONPATH=apps/api:packages/domain .venv/bin/python tests/smoke_postgres_migration.py
```

The harness requires local PostgreSQL tools. If they are not on PATH, configure `OUTLANDS_PG_BIN`, `OUTLANDS_PG_SHARE` and, if needed, `OUTLANDS_PG_LIB`. It creates only a temporary private cluster, disables PostgreSQL TCP listening, and removes the cluster on exit. It does not connect to an existing database.

Set `TMO_BROWSER_E2E=1` for the additional connected browser checks. Those also need local Chrome, Node and installed web dependencies. Read [test operations](docs/test-operations.md) first. No installer, credential prompt, remote service or production account is included.

## Source map

| Directory | Responsibility |
| --- | --- |
| `apps/web` | Browser interface, fixture tests and Vite configuration |
| `apps/api/tmo_api` | HTTP adapter, trusted-principal seam and PostgreSQL repository |
| `packages/domain/tmo_domain` | Pure workflow and calculation rules |
| `db/alembic` | Initial synthetic schema and append-only audit migration |
| `tests` | Unit/contract suites and disposable integration harnesses |
| `docs` | OpenAPI contract, diagrams, decisions and teaching material |

Start with [SECURITY.md](SECURITY.md), [PROVENANCE.md](PROVENANCE.md) and [LICENSING.md](LICENSING.md). Dependency implementations, installed environments, databases and private review receipts are excluded from the source package.

## License and publication context

The selected original material in this edition uses [Apache-2.0](LICENSE), with project attribution in [NOTICE](NOTICE). Third-party dependencies retain their own licenses. See [license scope](LICENSING.md) and [provenance](PROVENANCE.md).

The historical validation JSON retains the earlier local technical-review record. The separate [seeded replay result](docs/seeded-workflow-result.json) records the new fictional estimate exercise. [Publication notes](PUBLICATION-NOTES.md) describe the evidence for each edition.

## Continuous integration

[Workflow Lab CI](.github/workflows/ci.yml) checks a clean Python 3.12 install and backend suites, a clean Node 24 install with UI fixtures/build, and independent Python/npm advisory audits. Jobs use GitHub-hosted runners, read-only repository permissions, pinned actions and no private server credentials. Audits fail on findings or collection errors and do not auto-fix locks. Read [CI scope and reproduction limits](docs/ci.md); actual check results are tied to their commit and are separate from the historical connected PostgreSQL/Chrome evidence.
