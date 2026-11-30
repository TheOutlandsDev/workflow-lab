# Publication notes and technical evidence

The selected original code and teaching material in this edition use Apache-2.0 as set out in LICENSE and LICENSING.md. Third-party terms are separate. The [seeded replay](METHODS.md) has its own test result.

## Historical and current evidence

The original 35-file PROGRAM-SHA256SUMS had SHA-256 `0b6aee961223fb97bf1c0688fbb34cb8e8dda32cfae5914b60a3ec2a0514821e`. The dependency-remediation edition covered 36 files, adding the hash-pinned pip bootstrap. Three existing dependency inputs deliberately change: certifi in the Python lock, and the Vitest package declaration/npm lock. The other 32 original application/config/test files stayed unchanged at that stage. The changed inputs require their own per-commit CI results; the older connected results do not certify the updated environment. The retained evidence reports 33 backend methods and eight mocked UI cases, with connected integration stages counted separately.

The unchanged [historical validation JSON](docs/validation-results.json) retains its earlier `publication.license = UNASSIGNED` and `uploaded = false` snapshot. Read [license scope](LICENSING.md) and [LICENSE](LICENSE) for this edition.

The seeded edition keeps the application and migration source unchanged and adds the frozen job, expected answers and replay harness. The current 39-entry program checksum list includes the seeded test and fixtures. The [source manifest](SOURCE-MANIFEST.json) identifies the files in this edition.

## Scope stays synthetic

No production login, session revocation, standing deployment, real customer record or approved business policy is provided. Default API storage is volatile; the database exercise is disposable. Synthetic restore and mobile viewport checks do not prove production recovery or physical-device acceptance. At the original review stage, clean dependency installation, artifact authentication and a current advisory audit were unverified. The newer CI workflow separately checks clean installation and advisory services for its exact commit; those checks do not independently authenticate every upstream artifact or retroactively change the earlier evidence. See docs/ci.md for current scope and result interpretation.

No private baselines, review receipts, raw test logs, source history, credentials, live data, runtime databases, installed dependencies or environment directories are part of this source selection. There is no automatic upload, deployment or package-registry publication action. The web package's `private: true` is an npm publish guard, not a statement about GitHub repository visibility.
