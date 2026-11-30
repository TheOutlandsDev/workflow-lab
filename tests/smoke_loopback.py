"""One-shot synthetic HTTP smoke test; starts and stops a loopback server."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time

import httpx


PROJECT = Path(__file__).resolve().parents[1]


def main() -> None:
    env = {key: value for key, value in os.environ.items()
           if key in {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TMP", "TEMP",
                      "SYSTEMROOT", "LD_LIBRARY_PATH"}}
    env.update(TMO_SYNTHETIC_PREVIEW="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONNOUSERSITE="1", PYTHONPATH=os.pathsep.join((
                   str(PROJECT / "apps/api"), str(PROJECT / "packages/domain"))))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", 8791))
    with tempfile.TemporaryFile(mode="w+t") as log, socket.socket(
            socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 8791))
        listener.listen(128)
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "tmo_api.main:app",
             "--host", "127.0.0.1", "--port", "8791", "--fd", str(listener.fileno())],
            cwd=PROJECT, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True, pass_fds=(listener.fileno(),),
        )
        listener.close()
        try:
            with httpx.Client(base_url="http://127.0.0.1:8791", trust_env=False,
                              timeout=2) as client:
                for _ in range(50):
                    if server.poll() is not None:
                        raise RuntimeError("candidate server exited before readiness")
                    try:
                        if client.get("/api/v1/meta").status_code == 200:
                            if server.poll() is not None:
                                raise RuntimeError("candidate server exited during readiness")
                            break
                    except httpx.TransportError:
                        pass
                    if server.poll() is not None:
                        raise RuntimeError("synthetic server exited before readiness")
                    time.sleep(0.1)
                else:
                    raise RuntimeError("synthetic server was not ready")

                customer = client.post("/api/v1/customers", json={
                    "name": "Synthetic Loopback Homeowner"})
                assert customer.status_code == 201, customer.text
                customer_id = customer.json()["id"]
                prop = client.post(f"/api/v1/customers/{customer_id}/properties", json={
                    "address": "40 Example Street"})
                assert prop.status_code == 201, prop.text
                job = client.post("/api/v1/jobs", json={
                    "customer_id": customer_id, "property_id": prop.json()["id"],
                    "category": "BOILER", "scope_summary": "Synthetic circulator"})
                assert job.status_code == 201, job.text
                created = client.post(f"/api/v1/jobs/{job.json()['id']}/estimates")
                assert created.status_code == 201, created.text
                revision = created.json()["revision"]
                draft = {
                    "version": 1, "scope": "Synthetic supply and install",
                    "lines": [{"category": "MATERIAL", "description": "Synthetic part",
                               "quantity": "1.0000", "unit_cost": "100.0000"}],
                    "policy": {"version": "synthetic-preview-v1",
                               "method": "TARGET_GROSS_MARGIN", "rate": "0.250000",
                               "contingency_rate": "0.000000", "overhead_rate": "0.100000"},
                }
                saved = client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                     json=draft)
                assert saved.status_code == 200, saved.text
                calc = client.post(f"/api/v1/estimate-revisions/{revision['id']}/calculate")
                assert calc.status_code == 200, calc.text
                assert calc.json()["price_before_tax"] == "146.67", calc.text
                assert calc.json()["can_submit_or_issue"] is False, calc.text
                print("LIVE LOOPBACK PASS: customer → property → job → draft estimate; "
                      "$146.67 decimal price; release blocked")
        finally:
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
            if sys.exc_info()[0] is not None:
                log.seek(0)
                print(log.read()[-2000:], file=sys.stderr)


if __name__ == "__main__":
    main()
