OUTLANDS // BEYOND THE WALL

# Continuous integration and dependency checks

The [Workflow Lab CI workflow](../.github/workflows/ci.yml) runs on pushes to main, pull requests targeting main and explicit manual dispatch. Its four independent jobs use fresh GitHub-hosted Ubuntu 24.04 runners. Use the Actions tab to check the run for the commit under review.

| Job | What a successful run establishes | Boundary |
| --- | --- | --- |
| Clean Python install and backend tests | A new Python 3.12 virtual environment installed the pinned requirement set from wheels, pip check passed and the backend suites passed | The existing suite has 33 methods; no database, HTTP listener or browser is started |
| Clean Node install, UI fixtures and build | npm ci accepted package/lock consistency and integrity, the installed dependency tree passed npm ls, UI fixtures passed and TypeScript/Vite built | The existing eight cases use mocked fetch; this is not a connected browser exercise |
| Python advisory audit | pip-audit queried its advisory service for the fully pinned application requirement set without resolving or installing the application | Findings, skipped/collection failures and service errors must not be called a clean audit |
| npm advisory audit | npm queried the full lock, including development and optional dependencies, using npm's default failure policy | A successful audit means no known advisory was reported by that service at that time, not an absence of all vulnerabilities |

## Clean installation and scope

Python 3.12 selects the latest available patch through setup-python with check-latest enabled; the exact runtime is logged. The historical local review used Python 3.10. The updated 26-pin application lock changes certifi to 2026.10.19; all other application pins remain unchanged. A successful new job establishes the compatibility it actually exercised. Python 3.10 is end of life and is not the new CI runtime. Node is pinned to 24.21.0; optional native package engines require a sufficiently recent Node 24 patch. The workflow records actual interpreter/package-manager versions and the installed Python closure.

The backend environment is created under the fresh runner's temporary directory. It does not inherit host site-packages or a prior virtual environment. Before either application or audit-tool installation, each new Python venv installs pip 26.2.2 from the separate bootstrap file using its independently reviewed wheel SHA-256 and --require-hashes. The workflow records pip before and after bootstrap. Updating the application certifi package alone does not update pip's vendored certificate bundle. TLS verification stays enabled. pip then uses isolated configuration, no download cache and wheel-only application installation. The Python lock contains version pins without artifact hashes; a successful installation is not an independently authenticated/reproducible-wheel claim.

The exact Vitest pin is 4.1.12. The targeted lock regeneration removes Tinypool and resolves @vitest/mocker to 4.1.12, while React, Vite, TypeScript and jsdom remain at their earlier locked versions. This is a major test-tool migration from 3.2.7; selection and metadata review alone do not establish runtime acceptance. The unchanged eight fixture cases, clean install, tree check, build and full lock audit must pass for the updated commit. TypeScript build scope covers src rather than every test/config file.

The frontend job restores no dependency cache and uses its own temporary npm cache. npm ci installs the full reviewed lock with development/optional packages, while --ignore-scripts suppresses lifecycle scripts. The build exercises the resulting native tooling. Do not remove optional packages or run a script/rebuild fallback merely to conceal an install failure.

The audit tool is pinned separately to pip-audit 2.10.1 in its own virtual environment. It uses --strict --no-deps --disable-pip against the fully pinned application lock, with no --fix or vulnerability ignore list. npm audit likewise performs no automatic fix or dependency upgrade. Known advisories fail their job; collection/network errors are failures, not zero findings. No job uses continue-on-error.

## Permission and evidence boundary

All actions are official GitHub actions pinned to reviewed full commit IDs. The workflow grants only contents: read, checkout does not persist credentials, and no repository/provider/server secrets are supplied. There is no pull_request_target event, self-hosted runner, database service, scheduled polling, deployment, package publication, artifact upload or automatic commit.

Only the repository's synthetic source and separately obtained public dependencies are used. Normal GitHub check output is generated on those runners; original private server records, logs, baselines, accounts, addresses and evidence packets are not uploaded. Retained private review/download receipts stay local. Successful checks do not change repository visibility or grant another collaborator access.

The dependency-remediation edition identified 36 application, configuration, test and bootstrap files. The current list adds the seeded replay and its two fixtures. Three dependency inputs change from the original 35-file review; the other 32 original entries stay byte-identical. The historical manifest hash remains documented in PUBLICATION-NOTES and the historical validation JSON. The CI configuration and newer documentation are covered by SOURCE-MANIFEST rather than pretending the old test run measured the new workflow. The historical validation JSON keeps its original results and limits. Repeated CI runs are not added to a larger unique-test total.

PostgreSQL migration/reopen/restore and connected Chrome checks remain separate retained exercises; these four CI jobs do not rerun them. Production identity, physical-device acceptance, Windows/macOS behavior, production recovery and deployment remain outside these four jobs.

## Upstream references

- [Python version status](https://devguide.python.org/versions/)
- [Checkout v7.0.1 source](https://github.com/actions/checkout/tree/3d3c42e5aac5ba805825da76410c181273ba90b1)
- [Setup Python v7.0.0 source](https://github.com/actions/setup-python/tree/5fda3b95a4ea91299a34e894583c3862153e4b97)
- [Setup Node v7.1.0 source](https://github.com/actions/setup-node/tree/949feb2413d6458794dcd2491c4babbbce0c15c1)
- [pip-audit](https://github.com/pypa/pip-audit/tree/v2.10.1)
- [npm audit](https://docs.npmjs.com/cli/v11/commands/npm-audit/)

- [Python certificate incident and hash-pinned pip bootstrap](https://discuss.python.org/t/information-for-python-users-regarding-emudhra-emsign-ca-certificate-security-incident/109576)
- [pip 26.2.2 wheel metadata](https://pypi.org/project/pip/26.2.2/#files)
- [Vitest 4.1.12 backport release](https://github.com/vitest-dev/vitest/releases/tag/v4.1.12)
