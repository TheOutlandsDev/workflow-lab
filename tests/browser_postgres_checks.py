"""Real Chrome → React → API → disposable PostgreSQL synthetic smoke check."""
from __future__ import annotations

import json
import os
import pwd
import re
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import psycopg

from postgres_api_checks import (candidate_environment, require_unused_loopback_port,
                                 require_private_socket, running_api, stop_process)


PROJECT = Path(__file__).resolve().parents[1]


def result_directory() -> Path:
    path = Path(os.getenv("OUTLANDS_TEST_RESULTS_DIR", str(PROJECT / "test-results"))).expanduser()
    if path.is_symlink():
        raise RuntimeError("test results directory must not be a symlink")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path.resolve(strict=True)


def configured_tool(variable: str, fallback: str) -> str:
    selected = os.getenv(variable) or shutil.which(fallback)
    if not selected:
        raise RuntimeError(f"set {variable} or put {fallback} on PATH")
    path = Path(selected).expanduser().resolve(strict=True)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise RuntimeError(f"{variable} must select an executable file")
    return str(path)


@contextmanager
def running_vite():
    env = candidate_environment()
    require_unused_loopback_port(5173)
    npm = configured_tool("OUTLANDS_NPM_BIN", "npm")
    with tempfile.TemporaryFile(mode="w+t") as log:
        server = subprocess.Popen(
            [npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173", "--strictPort"],
            cwd=PROJECT / "apps/web", env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            with httpx.Client(base_url="http://127.0.0.1:5173", trust_env=False,
                              timeout=2) as client:
                for _ in range(50):
                    if server.poll() is not None:
                        raise RuntimeError("candidate Vite exited before readiness")
                    startup = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "",
                                     os.pread(log.fileno(), 65536, 0).decode(errors="replace"))
                    if "Local:" not in startup or "http://127.0.0.1:5173" not in startup:
                        time.sleep(0.1)
                        continue
                    try:
                        if client.get("/").status_code == 200:
                            if server.poll() is not None:
                                raise RuntimeError("candidate Vite exited during readiness")
                            break
                    except httpx.TransportError:
                        pass
                    if server.poll() is not None:
                        raise RuntimeError("synthetic Vite server exited during startup")
                    time.sleep(0.1)
                else:
                    raise RuntimeError("synthetic Vite server did not become ready")
            yield
        except BaseException:
            log.seek(0)
            print(log.read()[-2500:])
            raise
        finally:
            stop_process(server)


def chrome(*arguments: str) -> dict:
    node = configured_tool("OUTLANDS_NODE_BIN", "node")
    env = candidate_environment()
    env["OUTLANDS_TEST_RESULTS_DIR"] = str(result_directory())
    child = subprocess.Popen(
        [node, str(PROJECT / "tests/browser_cdp.mjs"), *arguments],
        cwd=PROJECT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = child.communicate(timeout=90)
    finally:
        stop_process(child)
    if child.returncode:
        raise RuntimeError("Chrome synthetic flow failed:\n" + stdout[-2000:]
                           + "\n" + stderr[-2500:])
    marker = next((line for line in stdout.splitlines()
                   if line.startswith("BROWSER_RESULT=")), None)
    if marker is None:
        raise RuntimeError("Chrome synthetic flow returned no result")
    return json.loads(marker.split("=", 1)[1])


def exercise_browser(socket_dir: Path, postgres_env: dict[str, str]) -> dict:
    require_private_socket(socket_dir)
    url = "http://127.0.0.1:5173"
    output = result_directory()
    desktop = output / "workflow-desktop.png"
    mobile = output / "workflow-mobile.png"
    reopened_mobile = output / "workflow-reopened-mobile.png"
    failure_screen = output / "workflow-save-conflict.png"
    with running_vite():
        with running_api(socket_dir, postgres_env, port=8000) as (_, first_pid):
            flow = chrome("flow", url, str(desktop), str(mobile))
            assert flow["price"] == "146.67" and flow["revisionCopied"] is True

        # A new API process reads the exact records created by Chrome through React.
        with psycopg.connect(dbname="postgres", user=pwd.getpwuid(os.getuid()).pw_name,
                             host=str(socket_dir), port=8792) as connection:
            row = connection.execute(
                "SELECT c.id AS customer_id,j.id AS job_id,e.id AS estimate_id "
                "FROM customers c JOIN jobs j ON j.customer_id=c.id "
                "JOIN estimates e ON e.job_id=j.id "
                "WHERE c.name='Fictional Client' "
                "AND j.scope_summary='Inspect fictional equipment'",
            ).fetchone()
            assert row is not None, "browser-created record chain missing"
            customer_id, job_id, estimate_id = map(str, row)

        with running_api(socket_dir, postgres_env, port=8000) as (_, second_pid):
            assert second_pid != first_pid
            persisted = chrome("verify", url, estimate_id, customer_id, job_id,
                               str(reopened_mobile))
            assert persisted["revision"] == 2 and persisted["cost"] == "100.0000"
            failures = chrome("failures", url, estimate_id, str(failure_screen))
            assert failures["reloaded"]["cost"] == "100.0000"
            navigation = chrome("navigation", url)
            assert navigation["prefillRetained"] is True
            assert navigation["reset"]["estimateCount"] == 2
        unavailable = chrome("unavailable", url)
        assert unavailable["state"]["selected"] is False
    result = {"flow": flow, "persisted": persisted, "failures": failures,
              "navigation": navigation,
              "unavailable": unavailable, "failure_screen": str(failure_screen),
              "desktop": str(desktop), "mobile": str(mobile),
              "reopened_mobile": str(reopened_mobile)}
    # Internal receipt: preserve exact synthetic observations and private output paths.
    # Exclusive creation keeps earlier run evidence intact.
    descriptor = os.open(output / "connected-checks.json",
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as receipt:
        json.dump(result, receipt, indent=2, sort_keys=True)
        receipt.write("\n")
    print("BROWSER LIVE PASS: Chrome click-through created customer → property → job → "
          "saved Decimal draft → revision 2; mobile layout and table scrolling checked")
    print("BROWSER RESTART PASS: second API process reopened persisted estimate "
          "and Decimal draft in Chrome on desktop and mobile")
    print("BROWSER FAILURE PASS: invalid decimal, injected 503 save failure, stale "
          "revision conflict and explicit reload preserved inputs without false success")
    print("BROWSER NAVIGATION PASS: prefilled first draft, unsaved cancellation, distinct "
          "estimate reset and saved-estimate switch persisted correctly")
    print("BROWSER OFFLINE PASS: unavailable API displayed recoverable errors without "
          "creating a selected customer")
    return result
