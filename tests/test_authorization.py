"""Synthetic identities exercise the trusted authorization seam, not login."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import httpx


class AuthorizationBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def test_principal_identifier_and_role_validation(self):
        from tmo_api.security import Principal
        with self.assertRaises(ValueError):
            Principal("someone@example.invalid", frozenset({"OPERATIONS_MANAGER"}))
        with self.assertRaises(ValueError):
            Principal("actor-1", frozenset({"UNRECOGNIZED"}))

    async def asyncSetUp(self):
        self.environment = patch.dict(os.environ, {"TMO_SYNTHETIC_PREVIEW": "1"}, clear=True)
        self.environment.start()
        from tmo_api.main import create_app
        from tmo_api.security import MemoryAuditSink, Principal
        from tmo_domain.foundation import SyntheticFoundation

        self.create_app, self.Principal = create_app, Principal
        self.store, self.audit = SyntheticFoundation(), MemoryAuditSink()
        self.clients: list[httpx.AsyncClient] = []
        self.manager = self.client(Principal("manager-1", frozenset({"OPERATIONS_MANAGER"})))

    async def asyncTearDown(self):
        for client in self.clients:
            await client.aclose()
        self.environment.stop()

    def client(self, principal):
        app = self.create_app(self.store, principal_resolver=lambda _request: principal,
                              audit_sink=self.audit)
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 50000)),
            base_url="http://testserver")
        self.clients.append(client)
        return client

    async def chain(self, name: str, email: str):
        customer = (await self.manager.post("/api/v1/customers", json={
            "name": name, "email": email})).json()
        prop = (await self.manager.post(
            f"/api/v1/customers/{customer['id']}/properties",
            json={"address": "10 Synthetic Street"})).json()
        job = (await self.manager.post("/api/v1/jobs", json={
            "customer_id": customer["id"], "property_id": prop["id"],
            "category": "BOILER", "scope_summary": "Synthetic boiler call"})).json()
        created = (await self.manager.post(f"/api/v1/jobs/{job['id']}/estimates")).json()
        return customer, prop, job, created

    async def test_assigned_field_scope_and_cost_denial(self):
        own = await self.chain("Synthetic One", "one@example.invalid")
        other = await self.chain("Synthetic Two", "two@example.invalid")
        field = self.client(self.Principal("field-1", frozenset({"FIELD_EMPLOYEE"}),
                                           frozenset({own[2]["id"]})))
        self.assertEqual([row["id"] for row in (await field.get("/api/v1/jobs")).json()],
                         [own[2]["id"]])
        self.assertEqual([row["id"] for row in (await field.get("/api/v1/customers")).json()],
                         [own[0]["id"]])
        self.assertEqual((await field.get(f"/api/v1/jobs/{own[2]['id']}")).status_code, 200)
        self.assertEqual((await field.get(f"/api/v1/properties/{own[1]['id']}")).status_code, 200)
        self.assertEqual((await field.get(f"/api/v1/jobs/{other[2]['id']}")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/customers/{other[0]['id']}")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/properties/{other[1]['id']}")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/customers/{other[0]['id']}/properties")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/jobs/{own[2]['id']}/estimates")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/estimates/{own[3]['estimate']['id']}")).status_code, 404)
        self.assertEqual((await field.post(
            f"/api/v1/estimate-revisions/{own[3]['revision']['id']}/calculate")).status_code, 404)
        self.assertEqual((await field.post("/api/v1/customers", json={
            "name": "Should fail"})).status_code, 403)
        # An untrusted request header cannot replace the server-supplied actor.
        self.assertEqual((await field.get(f"/api/v1/jobs/{other[2]['id']}", headers={
            "X-TMO-User": "manager-1", "X-TMO-Role": "OPERATIONS_MANAGER"})).status_code, 404)

    async def test_assignment_does_not_expose_other_property_of_same_customer(self):
        customer, assigned_property, assigned_job, _created = await self.chain(
            "Synthetic Multi Property", "multi@example.invalid")
        other_property = (await self.manager.post(
            f"/api/v1/customers/{customer['id']}/properties",
            json={"address": "20 Synthetic Street"})).json()
        other_job = (await self.manager.post("/api/v1/jobs", json={
            "customer_id": customer["id"], "property_id": other_property["id"],
            "category": "HVAC", "scope_summary": "Synthetic second property"})).json()
        field = self.client(self.Principal("field-multi", frozenset({"FIELD_EMPLOYEE"}),
                                           frozenset({assigned_job["id"]})))
        self.assertEqual((await field.get(f"/api/v1/customers/{customer['id']}")).status_code, 200)
        properties = (await field.get(
            f"/api/v1/customers/{customer['id']}/properties")).json()
        self.assertEqual([item["id"] for item in properties], [assigned_property["id"]])
        self.assertEqual((await field.get(f"/api/v1/properties/{other_property['id']}")).status_code, 404)
        self.assertEqual((await field.get(f"/api/v1/jobs/{other_job['id']}")).status_code, 404)

    async def test_field_job_view_excludes_unclassified_scope_and_cost_text(self):
        customer = (await self.manager.post("/api/v1/customers", json={
            "name": "Synthetic Field View", "email": "fieldview@example.invalid"})).json()
        prop = (await self.manager.post(
            f"/api/v1/customers/{customer['id']}/properties",
            json={"address": "30 Synthetic Street"})).json()
        office_job = (await self.manager.post("/api/v1/jobs", json={
            "customer_id": customer["id"], "property_id": prop["id"],
            "category": "BOILER", "scope_summary": "Internal cost $934, margin 42%"})).json()
        expected_keys = {"id", "number", "customer_id", "property_id",
                         "category", "status", "version"}
        for role in ("FIELD_EMPLOYEE", "FIELD_LEAD"):
            field = self.client(self.Principal(
                f"field-view-{role.lower()}", frozenset({role}),
                frozenset({office_job["id"]})))
            listed = (await field.get("/api/v1/jobs")).json()
            detail = (await field.get(f"/api/v1/jobs/{office_job['id']}")).json()
            self.assertEqual(len(listed), 1)
            self.assertEqual(set(listed[0]), expected_keys)
            self.assertEqual(set(detail), expected_keys)
            self.assertEqual(listed[0], detail)
            self.assertNotIn("Internal cost", repr(listed) + repr(detail))
            self.assertEqual((await field.get(f"/api/v1/jobs/{office_job['id']}/estimates")).status_code, 404)
        self.assertEqual((await self.manager.get(f"/api/v1/jobs/{office_job['id']}")).json()[
            "scope_summary"], "Internal cost $934, margin 42%")
        unassigned = self.client(self.Principal("field-unassigned", frozenset({"FIELD_EMPLOYEE"})))
        self.assertEqual((await unassigned.get("/api/v1/jobs")).json(), [])
        self.assertEqual((await unassigned.get(f"/api/v1/jobs/{office_job['id']}")).status_code, 404)

    async def test_office_read_admin_denial_anonymous_and_redacted_audit(self):
        customer, _prop, job, created = await self.chain(
            "Synthetic Private Name", "private@example.invalid")
        bookkeeper = self.client(self.Principal("bookkeeper-1", frozenset({"BOOKKEEPER"})))
        admin = self.client(self.Principal("sysadmin-1", frozenset({"SYSTEM_ADMIN"})))
        anonymous = self.client(None)
        self.assertEqual((await bookkeeper.get(f"/api/v1/estimates/{created['estimate']['id']}")).status_code, 200)
        self.assertEqual((await bookkeeper.patch(
            f"/api/v1/estimate-revisions/{created['revision']['id']}",
            json={"version": 1, "scope": "Changed", "lines": []})).status_code, 404)
        self.assertEqual((await admin.get("/api/v1/customers")).status_code, 403)
        self.assertEqual((await admin.get(f"/api/v1/jobs/{job['id']}")).status_code, 404)
        self.assertEqual((await anonymous.get("/api/v1/jobs")).status_code, 401)
        events = self.audit.events
        self.assertTrue(any(item.actor_id == "manager-1" and
                            item.action == "customer.create" and item.outcome == "SUCCEEDED"
                            and item.resource_id == customer["id"] for item in events))
        self.assertTrue(any(item.actor_id == "bookkeeper-1" and
                            item.action == "estimate.edit" and item.outcome == "DENIED"
                            for item in events))
        self.assertTrue(any(item.actor_id == "sysadmin-1" and item.outcome == "DENIED"
                            for item in events))
        self.assertTrue(any(item.actor_id == "anonymous" and item.outcome == "DENIED"
                            for item in events))
        audit_text = repr(events)
        for sensitive in ("Synthetic Private Name", "private@example.invalid", "Changed"):
            self.assertNotIn(sensitive, audit_text)
