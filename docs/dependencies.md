OUTLANDS // BEYOND THE WALL

# Dependencies and reproduction limits

The Python preview uses FastAPI/Pydantic/HTTPX/Uvicorn plus SQLAlchemy, Alembic and psycopg. `apps/api/requirements-preview.txt` records the direct test versions. `requirements-test-lock.txt` starts from the retained 26-pin Python closure and updates certifi to 2026.10.19 for current Python 3.12/Linux CI. The direct preview file is unchanged; pip 26.2.2 bootstrap requirements are separate from application pins.

The historical local review found 26 installed packages in its earlier closure and checked their declared active version constraints. These are version pins, not downloaded wheel hashes, a clean-install proof or an advisory clearance. The test tools were already present locally; this preparation did not install or upgrade them.

The historical frontend lockfile contained 161 dependency entries. The updated lock contains 154 non-root package entries after a targeted exact Vitest 4.1.12 resolution (three additions, ten removals and thirteen changed non-root entries). Tinypool is removed and @vitest/mocker resolves to 4.1.12. React 19.3.0, React-DOM 19.3.0, Vite 6.4.4, TypeScript 5.9.3 and jsdom 26.1.0 retain their exact locked records. The historical copied local test environment contained 111 installed package versions matching the earlier lock, with no missing required packages; other entries are optional platform variants. Resolved package URLs in the inspected lock are npm-registry URLs. The lock's upstream integrity fields are retained. Installed artifact bytes were not independently redownloaded or authenticated.

Install scripts are declared for esbuild and optional fsevents. The setup guide uses `npm ci --ignore-scripts`; platform/native-tool availability still needs checking after a fresh install. The successful review used an existing Linux dependency closure. Do not interpret it as Windows/macOS installation acceptance.

No dependency implementation, PostgreSQL executable, browser binary, virtual environment or node_modules tree is shipped. Their upstream licenses remain applicable when obtained separately. The selected original material uses Apache-2.0 as described in ../LICENSING.md; that project license does not relicense third-party dependencies.

The test review is limited to the versions and runtime recorded in VALIDATION.md. Review updates before changing locks. At the retained local-review stage, a dependency advisory audit and fresh install were unverified. The newer [CI workflow](ci.md) checks those bounded stages independently on hosted runners; its actual outcomes are per-commit checks. It does not retroactively turn the original installed environment into a clean-install proof.

## License boundaries in the source distribution

This package contains dependency declarations and lock metadata, not dependency implementations. Preserve upstream license/copyright notices when obtaining or redistributing those dependencies. The root LICENSE and NOTICE describe this project's selected original material; they do not claim that all installed software uses Apache-2.0. No blanket third-party license clearance is asserted.

A future package containing compiled web assets, a container, a wheel bundle, browser/PostgreSQL binaries or other dependencies needs a separate artifact-specific notice review. Those artifacts are outside this source-only selection.

## Dependency-remediation acceptance

The earlier hosted CI run passed clean installs, 33 backend methods and eight UI fixtures but failed the certifi and Vitest-related advisory gates. This edition updates certifi to 2026.10.19 and Vitest to 4.1.12, preserving full dependency audit policy and existing test assertions. The Python security notice also requires pip's vendored certificate bundle to change; each hosted venv first bootstraps the separate pip 26.2.2 wheel with a reviewed SHA-256. Only that bootstrap wheel is artifact-hash pinned; the application requirements remain version-pinned.

Fresh installation, tests/build, installed closure and both advisory-service results must be checked for the new commit. No ignore list, force fix, dependency override or severity exemption is added. An advisory-free audit at one time is not a guarantee that no vulnerability exists. This CI does not rerun the historical database/connected-browser exercises. See [CI scope](ci.md) and [publication notes](../PUBLICATION-NOTES.md).

## Published audit follow-up

The first public Workflow Lab audit flagged Vite 6.4.4 and `opentelemetry-api` 1.45.1. The update moves those packages to Vite 6.4.5 and `opentelemetry-api` 1.45.2. The React, API, database and seeded replay source stay at the published baseline. Both dependency audits continue using the repository's existing failure policy.

- [Vite advisory](https://github.com/vitejs/vite/security/advisories/GHSA-8g5g-mxqh-grgj)
- [OpenTelemetry advisory](https://github.com/open-telemetry/opentelemetry-python/security/advisories/GHSA-mf5v-w3w3-f6cg)
