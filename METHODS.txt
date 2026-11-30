OUTLANDS // BEYOND THE WALL

# Workflow Lab methods

The lab follows a fictional service job from a React worksheet through a FastAPI request, Decimal pricing and a PostgreSQL transaction. The seeded replay uses the actual API and repository. It checks what happens when a second process reopens a saved estimate and a stale edit arrives.

## One fictional job

The [job fixture](tests/fixtures/seeded-workflow/job.json) defines one fictional customer, property and job. The draft contains one material line, quantity `1.0000` and unit cost `100.0000`. The pricing policy applies zero contingency, 10% overhead and a 25% target gross margin.

The calculation starts from 100.00 in direct cost. Overhead contributes 10.00, making the priced base 110.00. Dividing by 0.75 (one minus the target margin) gives 146.666…, which rounds to **146.67 before tax**. The fixture's result cannot be submitted or issued. The [expected answers](tests/fixtures/seeded-workflow/expected.json) were written before running the replay.

## Run the check

Use Linux, the Python 3.12 environment described in the [README](README.md), and local PostgreSQL tooling. The [test operations guide](docs/test-operations.md) explains how to select the binaries and share directory when they are outside the usual paths.

```sh
.venv/bin/python -B tests/smoke_postgres_migration.py --seeded
```

The command runs Alembic migrations inside a new owner-private PostgreSQL cluster. PostgreSQL accepts only a private Unix socket. The API processes listen on loopback and terminate after their checks. The cluster and its records are removed on exit. The command prints a stable JSON result with test values, status codes and equality checks. It exits nonzero when an observed result differs from the expected answers.

| Step | Expected observation |
| --- | --- |
| Save version 1 of the fictional draft | HTTP 200 and saved version 2 |
| Stop the API and reopen through a second process | The same estimate and revision 1, still at version 2, with unit cost `100.0000` |
| Calculate with the saved version | Direct cost `100.00`, overhead `10.00`, priced base `110.00` and pre-tax price `146.67` |
| Attempt to replace the cost with `200.0000` using version 1 | HTTP 409 with `revision version conflict` |
| Fetch and calculate again | The saved estimate is unchanged and the pre-tax price remains `146.67` |

The expected version prevents a stale update from replacing committed state. Fetching the same revision through a second process checks persistence beyond the first API process. Comparing the full estimate response before and after the rejected write checks that the request did not alter saved data.

## Evidence and scope

The [seeded replay result](docs/seeded-workflow-result.json) records one passing Linux run with CPython 3.12.7 and PostgreSQL 14.24. This replay covers the HTTP/API and database behavior for one job. It does not exercise the browser or qualify production authentication, pricing policies, deployment or backup recovery. See [validation](VALIDATION.md) for the separate framework, storage and historical browser checks.

To extend the example, give a second fictional case an intended result before executing the application. Keep fixture inputs, expected answers and generated output as separate files so a result can be checked independently.
