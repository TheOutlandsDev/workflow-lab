"""Synthetic HTTP contract checks. Requires the project-local API test dependencies."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import httpx


class SyntheticApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.environment = patch.dict(os.environ, {"TMO_SYNTHETIC_PREVIEW": "1"}, clear=True)
        self.environment.start()
        from tmo_api.main import create_app

        self.create_app = create_app
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_app(), client=("127.0.0.1", 50000)),
            base_url="http://testserver",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        self.environment.stop()

    async def make_estimate(self):
        customer = await self.client.post("/api/v1/customers", json={
            "name": "Synthetic Homeowner", "email": "one@example.invalid"})
        self.assertEqual(customer.status_code, 201, customer.text)
        customer_id = customer.json()["id"]
        prop = await self.client.post(f"/api/v1/customers/{customer_id}/properties", json={
            "address": "10 Example Street"})
        self.assertEqual(prop.status_code, 201, prop.text)
        job = await self.client.post("/api/v1/jobs", json={
            "customer_id": customer_id, "property_id": prop.json()["id"],
            "category": "BOILER", "scope_summary": "Replace sample circulator"})
        self.assertEqual(job.status_code, 201, job.text)
        estimate = await self.client.post(f"/api/v1/jobs/{job.json()['id']}/estimates")
        self.assertEqual(estimate.status_code, 201, estimate.text)
        return customer.json(), prop.json(), job.json(), estimate.json()

    @staticmethod
    def draft(version=1):
        return {
            "version": version,
            "scope": "Supply and install sample circulator",
            "lines": [{"category": "MATERIAL", "description": "Synthetic part",
                       "quantity": "1.0000", "unit_cost": "100.0000"}],
            "policy": {"version": "synthetic-preview-v1", "method": "TARGET_GROSS_MARGIN",
                       "rate": "0.250000", "contingency_rate": "0.000000",
                       "overhead_rate": "0.100000"},
        }

    async def test_full_draft_flow_and_decimal_response(self):
        meta = await self.client.get("/api/v1/meta")
        self.assertEqual(meta.status_code, 200)
        self.assertFalse(meta.json()["final_approval_enabled"])
        customer, prop, job, created = await self.make_estimate()
        second = await self.client.post(f"/api/v1/customers/{customer['id']}/properties", json={
            "address": "20 Example Street"})
        self.assertEqual(second.status_code, 201)
        properties = await self.client.get(f"/api/v1/customers/{customer['id']}/properties")
        self.assertEqual(len(properties.json()), 2)
        self.assertEqual(prop["customer_id"], customer["id"])
        self.assertEqual(job["property_id"], prop["id"])

        estimate, revision = created["estimate"], created["revision"]
        listed = await self.client.get(f"/api/v1/jobs/{job['id']}/estimates")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual([item["id"] for item in listed.json()], [estimate["id"]])
        missing = await self.client.get("/api/v1/jobs/00000000-0000-0000-0000-000000000000/estimates")
        self.assertEqual(missing.status_code, 404)
        saved = await self.client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                        json=self.draft())
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["version"], 2)
        self.assertFalse(saved.json()["policy"]["confirmed"])
        calc = await self.client.post(f"/api/v1/estimate-revisions/{revision['id']}/calculate")
        self.assertEqual(calc.status_code, 200, calc.text)
        self.assertEqual(calc.json()["direct_cost"], "100.00")
        self.assertEqual(calc.json()["overhead_recovery"], "10.00")
        self.assertEqual(calc.json()["price_before_tax"], "146.67")
        for field in ("direct_cost", "contingency", "overhead_recovery", "priced_cost_base",
                      "price_before_tax", "trace_price"):
            self.assertIsInstance(calc.json()[field], str)
        self.assertFalse(calc.json()["can_submit_or_issue"])
        self.assertIn("tax_rule_unconfirmed", calc.json()["blockers"])
        stale_calc = await self.client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate?expected_version=1")
        self.assertEqual(stale_calc.status_code, 409)
        current_calc = await self.client.post(
            f"/api/v1/estimate-revisions/{revision['id']}/calculate?expected_version=2")
        self.assertEqual(current_calc.json()["price_before_tax"], "146.67")

        copied = await self.client.post(f"/api/v1/estimates/{estimate['id']}/revisions", json={
            "expected_revision_id": revision["id"], "expected_version": 2})
        self.assertEqual(copied.status_code, 201, copied.text)
        self.assertEqual(copied.json()["revision_no"], 2)
        self.assertEqual(copied.json()["version"], 1)
        self.assertEqual(copied.json()["state"], "DRAFT")
        current = await self.client.get(f"/api/v1/estimates/{estimate['id']}")
        self.assertEqual(current.json()["current_revision"]["id"], copied.json()["id"])
        frozen = await self.client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                         json=self.draft(version=2))
        self.assertEqual(frozen.status_code, 409)

    async def test_conflicts_duplicate_candidates_and_property_ownership(self):
        customer, prop, _job, created = await self.make_estimate()
        candidates = await self.client.get("/api/v1/customers/duplicate-candidates", params={
            "name": "Synthetic Homeowner"})
        self.assertEqual(candidates.status_code, 200)
        self.assertEqual([c["id"] for c in candidates.json()], [customer["id"]])
        repeated_email = await self.client.post("/api/v1/customers", json={
            "name": "Another Person", "email": "one@example.invalid"})
        self.assertEqual(repeated_email.status_code, 409)
        distinct = await self.client.post("/api/v1/customers", json={
            "name": "Synthetic Homeowner", "email": "two@example.invalid"})
        self.assertEqual(distinct.status_code, 201)
        wrong_property = await self.client.post("/api/v1/jobs", json={
            "customer_id": distinct.json()["id"], "property_id": prop["id"],
            "category": "HVAC", "scope_summary": "Synthetic call"})
        self.assertEqual(wrong_property.status_code, 422)

        estimate, revision = created["estimate"], created["revision"]
        saved = await self.client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                        json=self.draft())
        self.assertEqual(saved.status_code, 200)
        stale_edit = await self.client.patch(f"/api/v1/estimate-revisions/{revision['id']}",
                                             json=self.draft(version=1))
        self.assertEqual(stale_edit.status_code, 409)
        stale_copy = await self.client.post(f"/api/v1/estimates/{estimate['id']}/revisions", json={
            "expected_revision_id": revision["id"], "expected_version": 1})
        self.assertEqual(stale_copy.status_code, 409)

    async def test_invalid_and_unknown_fields_cannot_change_preview_policy(self):
        _customer, _prop, _job, created = await self.make_estimate()
        revision_id = created["revision"]["id"]
        base = self.draft()
        attempts = []
        confirmed = self.draft()
        confirmed["policy"]["confirmed"] = True
        attempts.append(confirmed)
        tax = self.draft()
        tax["policy"]["tax_mode"] = "EXEMPT"
        attempts.append(tax)
        release = self.draft()
        release["approved"] = True
        attempts.append(release)
        float_input = self.draft()
        float_input["lines"][0]["unit_cost"] = 100.0
        attempts.append(float_input)
        nonlabor = self.draft()
        nonlabor["lines"][0]["labor_base_rate"] = "NaN"
        attempts.append(nonlabor)
        huge_number = self.draft()
        huge_number["lines"][0]["unit_cost"] = "9" * 41
        attempts.append(huge_number)
        empty_policy_version = self.draft()
        empty_policy_version["policy"]["version"] = "   "
        attempts.append(empty_policy_version)
        for attempt in attempts:
            with self.subTest(attempt=attempt):
                response = await self.client.patch(f"/api/v1/estimate-revisions/{revision_id}",
                                                   json=attempt)
                self.assertEqual(response.status_code, 422, response.text)
        saved = await self.client.patch(f"/api/v1/estimate-revisions/{revision_id}", json=base)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json()["version"], 2)

    async def test_loopback_and_startup_guards(self):
        remote = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=self.create_app(), client=("198.51.100.7", 50000)),
            base_url="http://testserver",
        )
        try:
            response = await remote.get("/api/v1/meta")
            self.assertEqual(response.status_code, 403)
        finally:
            await remote.aclose()
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                self.create_app()
        with patch.dict(os.environ, {"TMO_SYNTHETIC_PREVIEW": "1", "DATABASE_URL": "synthetic"},
                        clear=True):
            with self.assertRaises(RuntimeError):
                self.create_app()

    async def test_openapi_error_shapes_match_actual_responses(self):
        from tmo_api.main import ErrorDetail, ValidationErrorDetail
        from tmo_api.security import Principal

        _customer, _prop, _job, created = await self.make_estimate()
        revision_path = f"/api/v1/estimate-revisions/{created['revision']['id']}"
        validation_attempt = self.draft()
        validation_attempt["lines"][0]["quantity"] = 1.0
        invalid_decimal = self.draft()
        invalid_decimal["lines"][0]["quantity"] = "not-a-decimal"
        invalid_policy = self.draft()
        invalid_policy["policy"]["version"] = "   "
        responses = []
        for payload, detail_type in ((validation_attempt, list),
                                     (invalid_decimal, str), (invalid_policy, str)):
            response = await self.client.patch(revision_path, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
            self.assertIsInstance(response.json()["detail"], detail_type)
            ValidationErrorDetail.model_validate(response.json())
            responses.append(("/api/v1/estimate-revisions/{revision_id}", "patch", response))

        saved = await self.client.patch(revision_path, json=self.draft())
        self.assertEqual(saved.status_code, 200, saved.text)
        stale = await self.client.patch(revision_path, json=self.draft())
        self.assertEqual(stale.status_code, 409, stale.text)
        responses.append(("/api/v1/estimate-revisions/{revision_id}", "patch", stale))
        missing = await self.client.get("/api/v1/customers/00000000-0000-0000-0000-000000000000")
        self.assertEqual(missing.status_code, 404, missing.text)
        responses.append(("/api/v1/customers/{customer_id}", "get", missing))

        for principal, expected_status in ((None, 401),
                    (Principal("synthetic-admin", frozenset({"SYSTEM_ADMIN"})), 403)):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.create_app(
                    principal_resolver=lambda _request, value=principal: value),
                    client=("127.0.0.1", 50000)), base_url="http://testserver"
            ) as client:
                response = await client.get("/api/v1/customers")
            self.assertEqual(response.status_code, expected_status, response.text)
            responses.append(("/api/v1/customers", "get", response))

        schema = self.create_app().openapi()
        detail_union = schema["components"]["schemas"]["ValidationErrorDetail"]["properties"]["detail"]["anyOf"]
        self.assertEqual({branch.get("type") for branch in detail_union}, {"string", "array"})
        for path, method, response in responses:
            documented = schema["paths"][path][method]["responses"][str(response.status_code)]
            model = "ValidationErrorDetail" if response.status_code == 422 else "ErrorDetail"
            self.assertEqual(documented["content"]["application/json"]["schema"]["$ref"],
                             f"#/components/schemas/{model}")
            if response.status_code != 422:
                ErrorDetail.model_validate(response.json())
        self.assertFalse(schema.get("components", {}).get("securitySchemes"))


if __name__ == "__main__":
    unittest.main()
