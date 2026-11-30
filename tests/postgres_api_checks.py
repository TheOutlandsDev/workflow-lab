"""API persistence checks used inside the disposable PostgreSQL smoke test."""
from __future__ import annotations

import asyncio
import os
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import httpx
import psycopg


PROJECT = Path(__file__).resolve().parents[1]


def candidate_environment(base: dict[str, str] | None = None) -> dict[str, str]:
    """Keep tooling configuration, never inherited application/database secrets."""
    allowed = {"PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TMP", "TEMP",
               "SYSTEMROOT", "LD_LIBRARY_PATH", "TMO_BROWSER_E2E",
               "OUTLANDS_PG_BIN", "OUTLANDS_PG_SHARE", "OUTLANDS_PG_LIB",
               "OUTLANDS_CHROME_BIN", "OUTLANDS_CHROME_NO_SANDBOX",
               "OUTLANDS_NODE_BIN", "OUTLANDS_NPM_BIN", "OUTLANDS_TEST_RESULTS_DIR",
               "OUTLANDS_BROWSER_FILE_ROOT"}
    source = os.environ if base is None else base
    env = {key: value for key, value in source.items() if key in allowed}
    env.update(TMO_SYNTHETIC_PREVIEW="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1",
               PGPASSFILE=os.devnull, PGSERVICEFILE=os.devnull,
               PYTHONPATH=os.pathsep.join((str(PROJECT / "apps/api"),
                                          str(PROJECT / "packages/domain"))))
    return env


def require_unused_loopback_port(port: int) -> None:
    """Refuse occupied ports before starting; never reuse an existing service."""
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("test port must be an unprivileged TCP port")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", port))


@contextmanager
def reserved_loopback_listener(port: int):
    """Hold one test listener across exec; permit own closed TCP connections."""
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        raise ValueError("test port must be an unprivileged TCP port")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
        yield listener


def require_private_socket(socket_dir: Path) -> Path:
    path = Path(socket_dir)
    if not path.is_absolute() or path.is_symlink() or path.name != "socket":
        raise RuntimeError("a disposable private test socket is required")
    path = path.resolve(strict=True)
    if not path.parent.name.startswith("tmo-pg-"):
        raise RuntimeError("test socket must belong to a disposable cluster")
    for directory in (path, path.parent):
        info = directory.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise RuntimeError("test cluster directories must be owner-private")
    if not stat.S_ISSOCK((path / ".s.PGSQL.8792").stat().st_mode):
        raise RuntimeError("private test PostgreSQL socket is unavailable")
    return path


def stop_process(server: subprocess.Popen) -> None:
    """Stop only this new process session, including any tooling children."""
    try:
        os.killpg(server.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        server.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(server.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        server.wait(timeout=3)
    # A tooling parent may exit before a grandchild; clear its own remaining group.
    try:
        os.killpg(server.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def expected(response: httpx.Response, status: int) -> dict:
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


@contextmanager
def running_api(socket_dir: Path, postgres_env: dict[str, str], port: int = 8793):
    socket_dir = require_private_socket(socket_dir)
    require_unused_loopback_port(port)
    env = dict(candidate_environment(postgres_env), TMO_SYNTHETIC_DB_SOCKET=str(socket_dir))
    with tempfile.TemporaryFile(mode="w+t") as log, reserved_loopback_listener(port) as listener:
        # Keep ownership of this exact loopback listener across process launch.
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "tmo_api.db_preview:app",
             "--host", "127.0.0.1", "--port", str(port), "--fd", str(listener.fileno())],
            cwd=PROJECT, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True, pass_fds=(listener.fileno(),),
        )
        listener.close()
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                              timeout=2) as client:
                for _ in range(50):
                    if server.poll() is not None:
                        raise RuntimeError("candidate API exited before readiness")
                    try:
                        if client.get("/api/v1/meta").status_code == 200:
                            if server.poll() is not None:
                                raise RuntimeError("candidate API exited during readiness")
                            break
                    except httpx.TransportError:
                        pass
                    if server.poll() is not None:
                        raise RuntimeError("database preview API exited during startup")
                    time.sleep(0.1)
                else:
                    raise RuntimeError("database preview API was not ready")
                yield client, server.pid
        except BaseException:
            log.seek(0)
            print(log.read()[-2500:], file=sys.stderr)
            raise
        finally:
            stop_process(server)


def draft(version: int, cost: str = "100.0000") -> dict:
    return {
        "version": version, "scope": "Synthetic supply and install",
        "lines": [{"category": "MATERIAL", "description": "Synthetic part",
                   "quantity": "1.0000", "unit_cost": cost}],
        "policy": {"version": "synthetic-preview-v1", "method": "TARGET_GROSS_MARGIN",
                   "rate": "0.250000", "contingency_rate": "0.000000",
                   "overhead_rate": "0.100000"},
    }


def rollback_through_api(socket_dir: Path, revision_id: str, estimate_id: str) -> None:
    sys.path.insert(0, str(PROJECT / "apps/api"))
    sys.path.insert(0, str(PROJECT / "packages/domain"))
    require_private_socket(socket_dir)
    safe_env = candidate_environment()
    with patch.dict(os.environ, safe_env, clear=True):
        from tmo_api.main import create_app
        from tmo_api.postgres_repository import PostgresSyntheticRepository

        class FaultyRepository(PostgresSyntheticRepository):
            def _audit_success(self, connection, action, kind, identity):
                super()._audit_success(connection, action, kind, identity)
                raise RuntimeError("synthetic fault after audit insert")

        with psycopg.connect(dbname="postgres", host=str(socket_dir), port=8792) as connection:
            before = connection.execute(
                "SELECT count(*) FROM audit_events WHERE action='estimate.edit' "
                "AND resource_id=%s AND outcome='SUCCEEDED'", (revision_id,)).fetchone()[0]

        async def check() -> None:
            faulty = create_app(store=FaultyRepository(str(socket_dir)))
            transport = httpx.ASGITransport(
                app=faulty, client=("127.0.0.1", 50000), raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport,
                                         base_url="http://testserver") as client:
                response = await client.patch(f"/api/v1/estimate-revisions/{revision_id}",
                                              json=draft(1, "200.0000"))
                assert response.status_code == 500, response.text

            clean = create_app(store=PostgresSyntheticRepository(str(socket_dir)))
            transport = httpx.ASGITransport(app=clean, client=("127.0.0.1", 50000))
            async with httpx.AsyncClient(transport=transport,
                                         base_url="http://testserver") as client:
                current = expected(await client.get(f"/api/v1/estimates/{estimate_id}"), 200)
                revision = current["current_revision"]
                assert revision["id"] == revision_id
                assert revision["version"] == 1
                assert revision["lines"][0]["unit_cost"] == "100.0000"
                calc = expected(await client.post(
                    f"/api/v1/estimate-revisions/{revision_id}/calculate"), 200)
                assert calc["price_before_tax"] == "146.67"

        asyncio.run(check())
        with psycopg.connect(dbname="postgres", host=str(socket_dir), port=8792) as connection:
            after = connection.execute(
                "SELECT count(*) FROM audit_events WHERE action='estimate.edit' "
                "AND resource_id=%s AND outcome='SUCCEEDED'", (revision_id,)).fetchone()[0]
            assert after == before
    print("API ROLLBACK PASS: injected failure rolled back business row and success audit event")


def concurrent_snapshot_check(socket_dir: Path, revision_id: str,
                              estimate_id: str) -> None:
    """Commit a second connection between a composite read's two SELECTs."""
    from tmo_api.postgres_repository import PostgresSyntheticRepository
    from tmo_api.security import Principal, as_audit_actor
    from tmo_domain.pricing import EstimateLine, PricingPolicy
    from decimal import Decimal

    writer = PostgresSyntheticRepository(str(socket_dir))

    class InterleavedRepository(PostgresSyntheticRepository):
        def __init__(self, path: str):
            super().__init__(path)
            self.on_header_read = None

        def _revision(self, connection, row):
            if self.on_header_read is not None:
                callback, self.on_header_read = self.on_header_read, None
                callback()
            return super()._revision(connection, row)

    reader = InterleavedRepository(str(socket_dir))
    old = writer.get_revision(revision_id)
    assert old.version == 1 and old.lines[0].unit_cost == Decimal("100.0000")

    def edit_between_selects():
        with as_audit_actor(Principal("synthetic-test-writer", frozenset({"OPERATIONS_MANAGER"}))):
            writer.update_draft(
                revision_id, 1, old.scope,
                (EstimateLine(category="MATERIAL", description="Synthetic part",
                              quantity=Decimal("1.0000"), unit_cost=Decimal("200.0000")),),
                PricingPolicy(version="synthetic-preview-v2", method="MARKUP",
                              rate=Decimal("0.000000"),
                              contingency_rate=Decimal("0.000000"),
                              overhead_rate=Decimal("0.100000")),
            )

    reader.on_header_read = edit_between_selects
    consistent_old = reader.get_revision(revision_id)
    current = writer.get_revision(revision_id)
    assert consistent_old.version == 1
    assert consistent_old.policy.version == "synthetic-preview-v1"
    assert consistent_old.lines[0].unit_cost == Decimal("100.0000")
    assert current.version == 2
    assert current.policy.version == "synthetic-preview-v2"
    assert current.lines[0].unit_cost == Decimal("200.0000")

    def copy_between_selects():
        with as_audit_actor(Principal("synthetic-test-writer", frozenset({"OPERATIONS_MANAGER"}))):
            writer.new_revision(estimate_id, revision_id, 2)

    reader.on_header_read = copy_between_selects
    estimate_before, revision_before = reader.get_estimate_snapshot(estimate_id)
    estimate_after, revision_after = writer.get_estimate_snapshot(estimate_id)
    assert estimate_before.current_revision_id == revision_before.id == revision_id
    assert revision_before.state == "DRAFT" and revision_before.version == 2
    assert estimate_after.current_revision_id == revision_after.id != revision_id
    assert revision_after.revision_no == 3
    print("API SNAPSHOT PASS: concurrent edit and revision copy did not mix committed versions")


def authorization_through_postgres(socket_dir: Path, allowed_job_id: str,
                                   denied_job_id: str, estimate_id: str) -> None:
    """A trusted synthetic field identity scopes persisted records too."""
    require_private_socket(socket_dir)
    safe_env = candidate_environment()
    with patch.dict(os.environ, safe_env, clear=True):
        from tmo_api.main import create_app
        from tmo_api.postgres_repository import PostgresSyntheticRepository
        from tmo_api.security import MemoryAuditSink, Principal

        actor = Principal("field-pg-1", frozenset({"FIELD_EMPLOYEE"}),
                          frozenset({allowed_job_id, "invalid-assignment"}))
        app = create_app(store=PostgresSyntheticRepository(str(socket_dir)),
                         principal_resolver=lambda _request: actor)
        try:
            create_app(store=PostgresSyntheticRepository(str(socket_dir)),
                       principal_resolver=lambda _request: actor,
                       audit_sink=MemoryAuditSink())
        except RuntimeError:
            pass
        else:
            raise AssertionError("persistent audit sink override unexpectedly accepted")

        async def check() -> None:
            transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 50000))
            async with httpx.AsyncClient(transport=transport,
                                         base_url="http://testserver") as client:
                jobs = expected(await client.get("/api/v1/jobs"), 200)
                assert [job["id"] for job in jobs] == [allowed_job_id]
                assert set(jobs[0]) == {"id", "number", "customer_id", "property_id",
                                        "category", "status", "version"}
                assert expected(await client.get(f"/api/v1/jobs/{allowed_job_id}"), 200) == jobs[0]
                assert "Internal cost $934" not in repr(jobs)
                expected(await client.get(f"/api/v1/jobs/{denied_job_id}"), 404)
                expected(await client.get(f"/api/v1/estimates/{estimate_id}"), 404)
                expected(await client.post(f"/api/v1/jobs/{allowed_job_id}/estimates"), 403)

        asyncio.run(check())
        with psycopg.connect(dbname="postgres", host=str(socket_dir), port=8792) as connection:
            assert connection.execute(
                "SELECT count(*) FROM audit_events WHERE actor_id=%s AND outcome='DENIED'",
                (actor.subject_id,)).fetchone()[0] >= 1
    print("API AUTHORIZATION PASS: persisted cross-job and estimate access denied "
          "to assigned synthetic field identity")


def exercise(socket_dir: Path, postgres_env: dict[str, str]) -> None:
    with running_api(socket_dir, postgres_env) as (client, first_pid):
        meta = expected(client.get("/api/v1/meta"), 200)
        assert meta["persistence"] is True
        assert meta["mode"] == "SYNTHETIC_PERSISTENT_PREVIEW"
        assert meta["audit_persistent"] is True
        assert meta["final_approval_enabled"] is False
        customer = expected(client.post("/api/v1/customers", json={
            "name": "Persisted Synthetic Homeowner", "email": "persist@example.invalid"}), 201)
        prop = expected(client.post(f"/api/v1/customers/{customer['id']}/properties",
                                    json={"address": "50 Example Street"}), 201)
        job = expected(client.post("/api/v1/jobs", json={
            "customer_id": customer["id"], "property_id": prop["id"],
            "category": "BOILER", "scope_summary": "Synthetic boiler call; Internal cost $934"}), 201)
        assert job["scope_summary"].endswith("Internal cost $934")
        created = expected(client.post(f"/api/v1/jobs/{job['id']}/estimates"), 201)
        estimate, revision = created["estimate"], created["revision"]
        listed = expected(client.get(f"/api/v1/jobs/{job['id']}/estimates"), 200)
        assert [item["id"] for item in listed] == [estimate["id"]]
        saved = expected(client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                      json=draft(1)), 200)
        assert saved["version"] == 2
        assert saved["lines"][0]["unit_cost"] == "100.0000"
        assert saved["policy"]["confirmed"] is False
        calc = expected(client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate"), 200)
        assert calc["price_before_tax"] == "146.67"
        assert calc["can_submit_or_issue"] is False
        expected(client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate?expected_version=1"), 409)
        assert expected(client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate?expected_version=2"), 200)[
            "price_before_tax"] == "146.67"
        expected(client.post("/api/v1/customers", json={
            "name": "Duplicate", "email": "persist@example.invalid"}), 409)
        expected(client.get("/api/v1/jobs/private@example.invalid"), 404)

    with running_api(socket_dir, postgres_env) as (client, second_pid):
        assert second_pid != first_pid
        assert expected(client.get(f"/api/v1/customers/{customer['id']}"), 200)["id"] == customer["id"]
        assert expected(client.get(f"/api/v1/properties/{prop['id']}"), 200)["customer_id"] == customer["id"]
        assert expected(client.get(f"/api/v1/jobs/{job['id']}"), 200)["property_id"] == prop["id"]
        listed = expected(client.get(f"/api/v1/jobs/{job['id']}/estimates"), 200)
        assert [item["id"] for item in listed] == [estimate["id"]]
        current = expected(client.get(f"/api/v1/estimates/{estimate['id']}"), 200)
        assert current["current_revision"]["version"] == 2
        assert current["current_revision"]["lines"][0]["unit_cost"] == "100.0000"
        assert expected(client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate"), 200)["price_before_tax"] == "146.67"
        other = expected(client.post("/api/v1/customers", json={
            "name": "Other Synthetic Homeowner", "email": "other@example.invalid"}), 201)
        expected(client.post("/api/v1/jobs", json={
            "customer_id": other["id"], "property_id": prop["id"],
            "category": "HVAC", "scope_summary": "Cross-owner attempt"}), 422)
        other_prop = expected(client.post(f"/api/v1/customers/{other['id']}/properties",
                                          json={"address": "60 Example Street"}), 201)
        other_job = expected(client.post("/api/v1/jobs", json={
            "customer_id": other["id"], "property_id": other_prop["id"],
            "category": "HVAC", "scope_summary": "Other synthetic call"}), 201)
        expected(client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                              json=draft(1, "200.0000")), 409)
        next_revision = expected(client.post(f"/api/v1/estimates/{estimate['id']}/revisions",
            json={"expected_revision_id": revision["id"], "expected_version": 2}), 201)
        assert next_revision["revision_no"] == 2
        assert next_revision["version"] == 1
        assert next_revision["lines"][0]["unit_cost"] == "100.0000"
        expected(client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                              json=draft(2)), 409)
        assert expected(client.get(f"/api/v1/estimates/{estimate['id']}"), 200)[
            "current_revision"]["id"] == next_revision["id"]
        assert client.post("/api/v1/approvals").status_code == 404

    print("API RESTART PASS: customer, property, job, Decimal draft and revision persisted across processes")
    authorization_through_postgres(socket_dir, job["id"], other_job["id"], estimate["id"])
    rollback_through_api(socket_dir, next_revision["id"], estimate["id"])
    concurrent_snapshot_check(socket_dir, next_revision["id"], estimate["id"])
    with psycopg.connect(dbname="postgres", host=str(socket_dir), port=8792) as connection:
        events = connection.execute(
            "SELECT actor_id, actor_roles, request_id, action, resource_type, "
            "resource_id, outcome, transaction_id FROM audit_events ORDER BY occurred_at"
        ).fetchall()
        successes = [row for row in events if row[6] == "SUCCEEDED"]
        assert len(successes) >= 10, successes
        assert all(row[0] in {"synthetic-local-operator", "synthetic-test-writer"}
                   and row[1] == ["OPERATIONS_MANAGER"] and row[2] and row[7] > 0
                   for row in successes)
        assert all(sum(other[2] == event[2] and other[3] == event[3]
                       and other[6] == "AUTHORIZED" for other in events) == 1
                   for event in successes if event[0] == "synthetic-local-operator")
        assert sum(row[3] == "customer.create" and row[5] == customer["id"]
                   and row[6] == "SUCCEEDED" for row in events) == 1
        assert any(row[3] == "job.read" and row[5] == "invalid-id" for row in events)
        assert "private@example.invalid" not in repr(events)
        event_id = connection.execute("SELECT id FROM audit_events LIMIT 1").fetchone()[0]
        from psycopg.errors import RaiseException
        try:
            connection.execute("UPDATE audit_events SET outcome='DENIED' WHERE id=%s", (event_id,))
        except RaiseException:
            connection.rollback()
        else:
            raise AssertionError("audit event update unexpectedly succeeded")
    print("API AUDIT PASS: durable, role and request correlated, redacted, append-only; "
          "successful writes logged in their data transaction")
