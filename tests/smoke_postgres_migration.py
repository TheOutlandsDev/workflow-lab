"""Disposable PostgreSQL migration and relational-constraint check.

Uses explicitly configured or locally discovered PostgreSQL tools, never a shared
service. Creates a private Unix socket and removes all data on exit. No downloads.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import pwd
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import time
from decimal import Decimal
from unittest.mock import patch
from uuid import uuid4

import psycopg
from psycopg.errors import CheckViolation, ForeignKeyViolation, RaiseException
from sqlalchemy.engine import URL

from postgres_api_checks import candidate_environment, exercise, stop_process
from browser_postgres_checks import exercise_browser
from seeded_workflow import exercise_seeded


PROJECT = pathlib.Path(__file__).resolve().parents[1]
PORT = 8792
BACKUP_TABLES = ("customers", "properties", "jobs", "estimates",
                 "estimate_revisions", "estimate_line_items", "audit_events")
SEQUENCES = ("synthetic_job_number_seq", "synthetic_estimate_number_seq")


def require_socket_path_length(socket_dir: pathlib.Path) -> None:
    """Check Linux sun_path bytes before initdb; never select a fallback location."""
    endpoint = socket_dir / f".s.PGSQL.{PORT}"
    byte_count = len(str(endpoint).encode("utf-8"))
    # Linux sockaddr_un.sun_path has 108 bytes including its terminating NUL.
    if byte_count > 107:
        raise RuntimeError(
            f"disposable PostgreSQL socket path is {byte_count} UTF-8 bytes; "
            "the Linux limit is 107. Set TMPDIR to a shorter owner-private directory "
            "and rerun. No cluster was initialized and no fallback location was used.")


def run(command: list[str], env: dict[str, str]) -> None:
    child = subprocess.Popen(command, cwd=PROJECT, env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             start_new_session=True)
    try:
        stdout, stderr = child.communicate(timeout=60)
    finally:
        stop_process(child)
    if child.returncode:
        raise RuntimeError(f"{command[-2:]} failed:\n{stdout[-4000:]}\n{stderr[-4000:]}")


def postgres_tools() -> tuple[pathlib.Path, pathlib.Path, pathlib.Path | None]:
    """Discover binaries only; never start or connect to an installed service."""
    configured = os.getenv("OUTLANDS_PG_BIN")
    if configured:
        binaries = pathlib.Path(configured).expanduser().resolve(strict=True)
    else:
        initdb = shutil.which("initdb")
        pg_config = shutil.which("pg_config")
        if initdb:
            binaries = pathlib.Path(initdb).resolve().parent
        elif pg_config:
            found = subprocess.run([pg_config, "--bindir"], text=True, capture_output=True,
                                   check=True, timeout=5, cwd=PROJECT,
                                   env=candidate_environment()).stdout.strip()
            binaries = pathlib.Path(found).resolve(strict=True)
        else:
            raise RuntimeError("set OUTLANDS_PG_BIN to the PostgreSQL test binary directory")
    share_config = os.getenv("OUTLANDS_PG_SHARE")
    if share_config:
        share = pathlib.Path(share_config).expanduser().resolve(strict=True)
    else:
        pg_config_path = binaries / "pg_config"
        pg_config = str(pg_config_path) if pg_config_path.is_file() else shutil.which("pg_config")
        if not pg_config:
            raise RuntimeError("set OUTLANDS_PG_SHARE to the matching PostgreSQL share directory")
        found = subprocess.run([pg_config, "--sharedir"], text=True, capture_output=True,
                               check=True, timeout=5, cwd=PROJECT,
                               env=candidate_environment()).stdout.strip()
        share = pathlib.Path(found).resolve(strict=True)
    library_config = os.getenv("OUTLANDS_PG_LIB")
    libraries = pathlib.Path(library_config).expanduser().resolve(strict=True) if library_config else None
    for binary in (binaries / "initdb", binaries / "postgres"):
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise RuntimeError("PostgreSQL test binary is missing or not executable")
    if not (share / "postgres.bki").is_file():
        raise RuntimeError("PostgreSQL test share directory is incomplete")
    return binaries, share, libraries


def expect_sql_error(connection: psycopg.Connection, error_type, statement: str,
                     args: tuple) -> None:
    try:
        connection.execute(statement, args)
        connection.commit()
    except error_type:
        connection.rollback()
    else:
        raise AssertionError(f"expected {error_type.__name__} from {statement.split()[0]}")


def copy_bytes(connection: psycopg.Connection, table: str) -> bytes:
    chunks = []
    with connection.cursor().copy(
            f"COPY (SELECT * FROM {table} ORDER BY id) TO STDOUT WITH (FORMAT binary)") as copy:
        for chunk in copy:
            chunks.append(chunk)
    return b"".join(chunks)


def synthetic_restore_drill(root: pathlib.Path, socket_dir: pathlib.Path,
                            user: str, env: dict[str, str]) -> None:
    """Export synthetic rows, restore to a different DB, and reconcile exactly.

    This application-level COPY drill is not a production backup procedure.
    """
    backup_dir = root / "synthetic-backup"
    backup_dir.mkdir(mode=0o700)
    manifest = {"tables": {}, "sequences": {}}
    with psycopg.connect(dbname="postgres", user=user, host=str(socket_dir), port=PORT) as source:
        for table in BACKUP_TABLES:
            data = copy_bytes(source, table)
            (backup_dir / f"{table}.bin").write_bytes(data)
            count = source.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            manifest["tables"][table] = {"count": count, "sha256": hashlib.sha256(data).hexdigest()}
        for sequence in SEQUENCES:
            value, called = source.execute(f"SELECT last_value,is_called FROM {sequence}").fetchone()
            manifest["sequences"][sequence] = [value, called]
    (backup_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

    with psycopg.connect(dbname="postgres", user=user, host=str(socket_dir),
                         port=PORT, autocommit=True) as admin:
        admin.execute("CREATE DATABASE tmo_restore_test")
    target_url = URL.create("postgresql+psycopg", username=user, database="tmo_restore_test",
                            query={"host": str(socket_dir), "port": str(PORT)})
    target_env = dict(env, DATABASE_URL=target_url.render_as_string(hide_password=False))
    run([sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"], target_env)

    with psycopg.connect(dbname="tmo_restore_test", user=user,
                         host=str(socket_dir), port=PORT) as target:
        target.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in BACKUP_TABLES:
            data = (backup_dir / f"{table}.bin").read_bytes()
            assert hashlib.sha256(data).hexdigest() == manifest["tables"][table]["sha256"]
            with target.cursor().copy(f"COPY {table} FROM STDIN WITH (FORMAT binary)") as copy:
                copy.write(data)
        for sequence, (value, called) in manifest["sequences"].items():
            target.execute("SELECT setval(%s,%s,%s)", (sequence, value, called))
        target.commit()

        for table in BACKUP_TABLES:
            assert target.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == \
                   manifest["tables"][table]["count"]
            assert hashlib.sha256(copy_bytes(target, table)).hexdigest() == \
                   manifest["tables"][table]["sha256"]
        for sequence, state in manifest["sequences"].items():
            assert list(target.execute(f"SELECT last_value,is_called FROM {sequence}").fetchone()) == state
        assert target.execute(
            "SELECT count(*) FROM estimate_line_items WHERE quantity=0.3333 "
            "AND unit_cost=3.0000").fetchone()[0] == 1
        assert manifest["tables"]["audit_events"]["count"] > 0
        assert target.execute("SELECT count(*) FROM audit_events").fetchone()[0] == \
               manifest["tables"]["audit_events"]["count"]
    print("POSTGRES RESTORE PASS: separate disposable database, all table counts and "
          "binary hashes, Decimal row, audit rows and sequence states reconciled")


def _main(seeded_only: bool = False) -> dict | None:
    binaries, share, libraries = postgres_tools()
    user = pwd.getpwuid(os.getuid()).pw_name
    env = candidate_environment()
    if libraries is not None:
        env["LD_LIBRARY_PATH"] = str(libraries)
    with tempfile.TemporaryDirectory(prefix="tmo-pg-") as temporary:
        root = pathlib.Path(temporary)
        root.chmod(0o700)
        data, socket_dir = root / "data", root / "socket"
        require_socket_path_length(socket_dir)
        socket_dir.mkdir(mode=0o700)
        run([str(binaries / "initdb"), "-D", str(data), "-L", str(share), "-U", user,
             "--auth-local=peer", "--auth-host=reject", "--no-locale",
             "--encoding=UTF8", "--no-sync", "--no-instructions"], env)
        log_path = root / "postgres.log"
        with log_path.open("w") as log:
            server = subprocess.Popen(
                [str(binaries / "postgres"), "-D", str(data), "-p", str(PORT),
                 "-c", "listen_addresses=", "-c", f"unix_socket_directories={socket_dir}",
                 "-c", "unix_socket_permissions=0700", "-c", "shared_buffers=16MB",
                 "-c", "max_connections=10", "-c", "fsync=off"],
                cwd=PROJECT, env=env, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True,
            )
            try:
                for _ in range(50):
                    try:
                        with psycopg.connect(dbname="postgres", user=user,
                                             host=str(socket_dir), port=PORT,
                                             connect_timeout=1):
                            break
                    except psycopg.OperationalError:
                        if server.poll() is not None:
                            raise RuntimeError("private PostgreSQL exited during startup")
                        time.sleep(0.1)
                else:
                    raise RuntimeError("private PostgreSQL was not ready")

                url = URL.create("postgresql+psycopg", username=user, database="postgres",
                                 query={"host": str(socket_dir), "port": str(PORT)})
                migration_env = dict(env, DATABASE_URL=url.render_as_string(hide_password=False))
                run([sys.executable, "-m", "alembic", "-c", "alembic.ini",
                     "upgrade", "head"], migration_env)

                if seeded_only:
                    return exercise_seeded(socket_dir, env)

                if os.getenv("TMO_BROWSER_E2E") == "1":
                    exercise_browser(socket_dir, env)

                customer, other_customer, prop, job = [uuid4() for _ in range(4)]
                estimate, revision = uuid4(), uuid4()
                with psycopg.connect(dbname="postgres", user=user,
                                     host=str(socket_dir), port=PORT) as connection:
                    connection.execute("INSERT INTO customers(id,name) VALUES (%s,%s)",
                                       (customer, "Synthetic Homeowner"))
                    connection.execute("INSERT INTO customers(id,name) VALUES (%s,%s)",
                                       (other_customer, "Other Synthetic Homeowner"))
                    connection.execute("INSERT INTO properties(id,customer_id,address) "
                                       "VALUES (%s,%s,%s)",
                                       (prop, customer, "10 Example Street"))
                    connection.execute("INSERT INTO jobs(id,job_number,customer_id,property_id,"
                                       "category,scope_summary) VALUES (%s,%s,%s,%s,%s,%s)",
                                       (job, "SYN-J-DB1", customer, prop,
                                        "BOILER", "Synthetic circulator"))
                    # The required current-revision pointer resolves at commit.
                    connection.execute("INSERT INTO estimates(id,job_id,estimate_number,"
                                       "current_revision_id) VALUES (%s,%s,%s,%s)",
                                       (estimate, job, "SYN-E-DB1", revision))
                    connection.execute("INSERT INTO estimate_revisions(id,estimate_id,"
                                       "revision_no) VALUES (%s,%s,%s)",
                                       (revision, estimate, 1))
                    connection.execute("INSERT INTO estimate_line_items(id,revision_id,"
                                       "position,category,description,quantity,unit_cost) "
                                       "VALUES (%s,%s,%s,%s,%s,%s,%s)",
                                       (uuid4(), revision, 0, "MATERIAL", "Synthetic part",
                                        Decimal("0.3333"), Decimal("3.0000")))
                    other_estimate, other_revision = uuid4(), uuid4()
                    connection.execute("INSERT INTO estimates(id,job_id,estimate_number,"
                                       "current_revision_id) VALUES (%s,%s,%s,%s)",
                                       (other_estimate, job, "SYN-E-DB2", other_revision))
                    connection.execute("INSERT INTO estimate_revisions(id,estimate_id,"
                                       "revision_no) VALUES (%s,%s,%s)",
                                       (other_revision, other_estimate, 1))
                    connection.commit()

                    expect_sql_error(connection, ForeignKeyViolation,
                        "INSERT INTO jobs(id,job_number,customer_id,property_id,category,"
                        "scope_summary) VALUES (%s,%s,%s,%s,%s,%s)",
                        (uuid4(), "SYN-J-BAD", other_customer, prop, "HVAC", "Wrong owner"))
                    expect_sql_error(connection, CheckViolation,
                        "INSERT INTO estimate_line_items(id,revision_id,position,category,"
                        "description,quantity,unit_cost,labor_base_rate) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                        (uuid4(), revision, 1, "MATERIAL", "Invalid labor component",
                         Decimal("1.0000"), Decimal("10.0000"), Decimal("2.0000")))
                    expect_sql_error(connection, CheckViolation,
                        "UPDATE estimate_revisions SET policy_confirmed=true WHERE id=%s",
                        (revision,))
                    expect_sql_error(connection, ForeignKeyViolation,
                        "UPDATE estimates SET current_revision_id=%s WHERE id=%s",
                        (other_revision, estimate))
                    # These are relational regressions, not only Python validation.
                    # Set a complete policy so the intended numeric CHECK is exercised.
                    policy_sql = (
                        "UPDATE estimate_revisions SET policy_version=%s,policy_method=%s,"
                        "policy_rate=%s,contingency_rate=%s,overhead_rate=%s WHERE id=%s")
                    invalid_policies = (
                        ("MARKUP", "-0.000001", "0", "0"),
                        ("MARKUP", "10.000001", "0", "0"),
                        ("MARKUP", "NaN", "0", "0"),
                        ("TARGET_GROSS_MARGIN", "-0.000001", "0", "0"),
                        ("TARGET_GROSS_MARGIN", "1", "0", "0"),
                        ("TARGET_GROSS_MARGIN", "NaN", "0", "0"),
                        ("MARKUP", "0", "-0.000001", "0"),
                        ("MARKUP", "0", "1.000001", "0"),
                        ("MARKUP", "0", "NaN", "0"),
                        ("MARKUP", "0", "0", "-0.000001"),
                        ("MARKUP", "0", "0", "1.000001"),
                        ("MARKUP", "0", "0", "NaN"),
                    )
                    for method, rate, contingency, overhead in invalid_policies:
                        expect_sql_error(connection, CheckViolation, policy_sql,
                            ("synthetic-invalid-policy", method, Decimal(rate),
                             Decimal(contingency), Decimal(overhead), revision))
                    audit_count = connection.execute(
                        "SELECT count(*) FROM audit_events").fetchone()[0]
                    connection.commit()
                    expect_sql_error(connection, RaiseException,
                                     "TRUNCATE TABLE audit_events", ())
                    assert connection.execute(
                        "SELECT count(*) FROM audit_events").fetchone()[0] == audit_count
                    connection.commit()
                    print("POSTGRES POLICY/AUDIT PASS: 12 invalid numeric policies "
                          "rejected; statement-level audit TRUNCATE rejected and rolled back")

                # A new connection proves the synthetic records persisted in the test database.
                with psycopg.connect(dbname="postgres", user=user,
                                     host=str(socket_dir), port=PORT) as connection:
                    row = connection.execute(
                        "SELECT e.current_revision_id, l.quantity, l.unit_cost "
                        "FROM estimates e JOIN estimate_line_items l ON l.revision_id=e.current_revision_id "
                        "WHERE e.id=%s", (estimate,)).fetchone()
                    assert row == (revision, Decimal("0.3333"), Decimal("3.0000")), row

                exercise(socket_dir, env)

                with psycopg.connect(dbname="postgres", user=user, host=str(socket_dir),
                                     port=PORT, connect_timeout=2) as connection:
                    count = connection.execute("SELECT count(*) FROM audit_events").fetchone()[0]
                    assert count > 0, "API exercise must leave synthetic audit rows"
                    connection.commit()
                    expect_sql_error(connection, RaiseException,
                                     "TRUNCATE TABLE audit_events", ())
                    assert connection.execute(
                        "SELECT count(*) FROM audit_events").fetchone()[0] == count
                print("POSTGRES AUDIT ROLLBACK PASS: populated audit rows survived rejected TRUNCATE")

                synthetic_restore_drill(root, socket_dir, user, env)

                run([sys.executable, "-m", "alembic", "-c", "alembic.ini",
                     "downgrade", "base"], migration_env)
                with psycopg.connect(dbname="postgres", user=user,
                                     host=str(socket_dir), port=PORT) as connection:
                    assert connection.execute(
                        "SELECT to_regclass('public.customers')").fetchone()[0] is None
                print("POSTGRES PASS: Alembic upgrade/rollback, persisted Decimal row, "
                      "property-owner FK, draft-only CHECK, revision pointer FK")
            except BaseException:
                log.flush()
                print(log_path.read_text()[-2500:], file=sys.stderr)
                raise
            finally:
                stop_process(server)
    print("POSTGRES CLEANUP PASS: private server stopped and temporary cluster removed")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeded", action="store_true", help="run the frozen job and expected answers")
    args = parser.parse_args()
    # The in-process psycopg checks also avoid inherited service/password files.
    with patch.dict(os.environ, candidate_environment(), clear=True):
        result = _main(seeded_only=args.seeded)
    if result is not None:
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
