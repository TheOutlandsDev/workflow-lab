"""Compare a disposable PostgreSQL workflow with independently written answers."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from postgres_api_checks import expected, running_api


FIXTURE = Path(__file__).resolve().parent / "fixtures" / "seeded-workflow"


def exercise_seeded(socket_dir: Path, postgres_env: dict[str, str]) -> dict:
    seed = json.loads((FIXTURE / "job.json").read_text(encoding="utf-8"))
    answers = json.loads((FIXTURE / "expected.json").read_text(encoding="utf-8"))

    with running_api(socket_dir, postgres_env) as (client, first_pid):
        customer = expected(client.post("/api/v1/customers", json=seed["customer"]), 201)
        prop = expected(client.post(
            f"/api/v1/customers/{customer['id']}/properties", json=seed["property"]), 201)
        job = expected(client.post("/api/v1/jobs", json={
            **seed["job"], "customer_id": customer["id"], "property_id": prop["id"],
        }), 201)
        created = expected(client.post(f"/api/v1/jobs/{job['id']}/estimates"), 201)
        estimate_id = created["estimate"]["id"]
        revision_id = created["revision"]["id"]
        revision_path = f"/api/v1/estimate-revisions/{revision_id}"
        estimate_path = f"/api/v1/estimates/{estimate_id}"
        save_response = client.patch(revision_path, json=seed["draft"])
        saved = expected(save_response, 200)

    with running_api(socket_dir, postgres_env) as (client, second_pid):
        reopen_response = client.get(estimate_path)
        reopened = expected(reopen_response, 200)
        revision = reopened["current_revision"]
        line, = revision["lines"]
        calculation_response = client.post(
            f"{revision_path}/calculate", params={"expected_version": revision["version"]})
        calculation = expected(calculation_response, 200)

        stale = deepcopy(seed["draft"])
        stale["lines"][0]["unit_cost"] = seed["stale_unit_cost"]
        if stale["lines"][0]["unit_cost"] == line["unit_cost"]:
            raise AssertionError("the stale edit must attempt to change the saved cost")
        conflict_response = client.patch(revision_path, json=stale)
        conflict = expected(conflict_response, 409)
        after_conflict = expected(client.get(estimate_path), 200)
        recalculation = expected(client.post(
            f"{revision_path}/calculate", params={"expected_version": revision["version"]}), 200)

    actual = {
        "save": {"http_status": save_response.status_code, "version": saved["version"]},
        "reopen": {
            "http_status": reopen_response.status_code,
            "different_api_process": first_pid != second_pid,
            "same_estimate": reopened["estimate"]["id"] == estimate_id,
            "same_saved_revision": revision["id"] == revision_id == saved["id"],
            "revision_no": revision["revision_no"],
            "version": revision["version"],
            "state": revision["state"],
            "quantity": line["quantity"],
            "unit_cost": line["unit_cost"],
        },
        "calculation": {
            "http_status": calculation_response.status_code,
            **{key: calculation[key] for key in (
                "direct_cost", "overhead_recovery", "priced_cost_base",
                "price_before_tax", "can_submit_or_issue",
            )},
        },
        "conflict": {
            "http_status": conflict_response.status_code,
            "detail": conflict["detail"],
            "saved_estimate_unchanged": after_conflict == reopened,
            "price_before_tax_after_conflict": recalculation["price_before_tax"],
        },
    }
    if json.dumps(actual, sort_keys=True) != json.dumps(answers, sort_keys=True):
        raise AssertionError(
            f"Seeded workflow did not match expected.json.\n"
            f"Expected: {json.dumps(answers, sort_keys=True)}\n"
            f"Actual:   {json.dumps(actual, sort_keys=True)}"
        )
    return {"result": "PASS", "synthetic_fixture": True, "observed": actual}
