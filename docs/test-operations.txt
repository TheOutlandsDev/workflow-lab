OUTLANDS // BEYOND THE WALL

# Isolated test operations

The default `tools/check.py` runs the backend unit/ASGI suites without starting an application listener. Add `--web` for the fixture suite and TypeScript/Vite build. It never installs dependencies.

The optional integration harnesses start only their own temporary resources:

| Harness | Resources | Cleanup |
| --- | --- | --- |
| `tests/smoke_loopback.py` | One synthetic API on loopback 8791 | Owned child terminated |
| `tests/smoke_postgres_migration.py` | Private temporary PostgreSQL cluster, Unix socket 8792, bounded API children | APIs stopped, PostgreSQL stopped, cluster removed |
| Database harness with `TMO_BROWSER_E2E=1` | Above plus API loopback 8000, UI loopback 5173 and a fresh headless Chrome profile | Owned processes/profile removed |

Use unused ports. API harnesses reserve their own sockets; Vite checks its own startup result rather than trusting another process's HTTP response. No existing PostgreSQL service, browser profile or production listener is a test dependency.

Configure `OUTLANDS_PG_BIN` and `OUTLANDS_PG_SHARE` for an existing PostgreSQL installation when it is not discovered on PATH. `OUTLANDS_PG_LIB` optionally supplies its runtime-library directory. Chrome may be selected with `OUTLANDS_CHROME_BIN`. Set `OUTLANDS_TEST_RESULTS_DIR` to a fresh private output directory for screenshots/results. No tool is downloaded automatically.

The database test uses private Unix sockets and peer authentication, with TCP disabled. Its full Unix-socket path must fit the Linux 107-byte limit; a long checkout/TMPDIR now fails before database initialization with guidance to choose a shorter owner-private temporary directory. PostgreSQL settings deliberately favor a disposable exercise, including fsync off. They are not deployment configuration. The synthetic restore drill copies rows into another disposable database and compares counts, hashes, Decimal data, audit rows and sequences; it is not a production backup design.

On PostgreSQL 14.24, the seeded replay may print `WARNING: password file "/dev/null" is not a plain file`. The harness sets `PGPASSFILE` to `/dev/null` and uses peer authentication on the temporary socket. Confirm the command exits with status `0` and compare its JSON with the [published seeded result](seeded-workflow-result.json).

Run only reviewed commands in a dedicated checkout. The tests include controlled failure injection and temporary database creation/removal. They do not scan external targets, use a real identity account, invoke a game/server control plane, or accept real company data.
