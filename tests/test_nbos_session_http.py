"""Real ASGI tests for the bounded reference-session HTTP lifecycle."""

import asyncio
import os
from unittest.mock import patch
import unittest

import httpx
from gateway import nbos_reference
from gateway.nbos_sessions import SessionStore

BEARER = "reference-http-session-test-only-token-0123456789012345"


class ReferenceSessionHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.original = nbos_reference.app.state.session_store
        nbos_reference.app.state.session_store = SessionStore()

    async def asyncTearDown(self):
        nbos_reference.app.state.session_store = self.original

    async def send(self, method, route, *, session_token=None, bearer=BEARER, **kwargs):
        headers = kwargs.pop("headers", {})
        if bearer is not None:
            headers["Authorization"] = "Bearer " + bearer
        if session_token is not None:
            headers["X-NBOS-Session-Token"] = session_token
        transport = httpx.ASGITransport(app=nbos_reference.app)
        with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": BEARER}):
            async with httpx.AsyncClient(
                transport=transport, base_url="http://127.0.0.1", timeout=5
            ) as client:
                return await client.request(method, route, headers=headers, **kwargs)

    async def create(self, ttl=900):
        response = await self.send("POST", "/sessions", json={"ttl_seconds": ttl})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.headers["cache-control"], "no-store")
        return response.json()

    async def test_session_lifecycle_and_authorized_transition(self):
        session = await self.create()
        route = "/sessions/" + session["session_id"]
        token = session["session_token"]
        self.assertEqual(session["version"], 0)
        self.assertEqual(len(token), 43)

        start = await self.send("GET", route, session_token=token)
        self.assertEqual(start.status_code, 200)
        self.assertEqual(start.json()["registers"], {})
        self.assertEqual(start.json()["version"], 0)
        self.assertNotIn("session_token", start.json())

        program = "/local.set --name=x --value=9\n/local.add --name=x --value=4"
        executed = await self.send(
            "POST", route + "/execute",
            session_token=token, json={"source": program, "expected_version": 0},
        )
        self.assertEqual(executed.status_code, 200)
        self.assertEqual(executed.json()["version"], 1)
        self.assertEqual(executed.json()["final_locals"], {"x": 13})
        self.assertEqual(
            [item["result"]["value"] for item in executed.json()["steps"]],
            [9, 13],
        )
        after = await self.send("GET", route, session_token=token)
        self.assertEqual(after.json()["version"], 1)
        self.assertEqual(after.json()["registers"], {"x": 13})

        revoked = await self.send("DELETE", route, session_token=token)
        self.assertEqual(revoked.status_code, 204)
        self.assertEqual(revoked.headers["cache-control"], "no-store")
        missing = await self.send("GET", route, session_token=token)
        self.assertEqual(missing.status_code, 404)

    async def test_sessions_are_isolated_even_with_same_gateway_bearer(self):
        first, second = await self.create(), await self.create()
        r1 = "/sessions/" + first["session_id"]
        r2 = "/sessions/" + second["session_id"]
        stored = await self.send(
            "POST", r1 + "/execute", session_token=first["session_token"],
            json={"source": "/local.set --name=secret --value=777",
                  "expected_version": 0},
        )
        self.assertEqual(stored.status_code, 200)

        for supplied in (None, "x" * 43, second["session_token"]):
            with self.subTest(unauthorized=supplied is None):
                blocked = await self.send("GET", r1, session_token=supplied)
                self.assertEqual(blocked.status_code, 404)
                self.assertNotIn("777", blocked.text)
        second_read = await self.send(
            "POST", r2 + "/execute", session_token=second["session_token"],
            json={"source": "/local.get --name=secret",
                  "expected_version": 0},
        )
        self.assertEqual(second_read.status_code, 422)
        self.assertEqual(second_read.json()["error"]["code"], "invalid_subset_program")

    async def test_compare_and_swap_one_winner_for_concurrent_updates(self):
        session = await self.create()
        route = "/sessions/" + session["session_id"]
        token = session["session_token"]

        async def write(value):
            return await self.send(
                "POST", route + "/execute", session_token=token,
                json={"source": f"/local.set --name=x --value={value}",
                      "expected_version": 0},
            )
        a, b = await asyncio.gather(write(11), write(22))
        self.assertEqual(sorted([a.status_code, b.status_code]), [200, 409])
        status = await self.send("GET", route, session_token=token)
        self.assertEqual(status.json()["version"], 1)
        self.assertIn(status.json()["registers"]["x"], [11, 22])

    async def test_failed_source_never_changes_version_or_registers(self):
        session = await self.create()
        route = "/sessions/" + session["session_id"]
        token = session["session_token"]
        valid = await self.send(
            "POST", route + "/execute", session_token=token,
            json={"source": "/local.set --name=x --value=1000000",
                  "expected_version": 0},
        )
        self.assertEqual(valid.status_code, 200)
        invalid = await self.send(
            "POST", route + "/execute", session_token=token,
            json={"source": "/status\n/local.add --name=x --value=1",
                  "expected_version": 1},
        )
        self.assertEqual(invalid.status_code, 422)
        self.assertNotIn("steps", invalid.json())
        self.assertNotIn("final_locals", invalid.json())
        info = await self.send("GET", route, session_token=token)
        self.assertEqual(info.json()["version"], 1)
        self.assertEqual(info.json()["registers"], {"x": 1000000})

    async def test_invalid_requests_and_wrong_gateway_bearer_fail_closed(self):
        denied = await self.send(
            "POST", "/sessions", json={}, bearer="wrong-token"
        )
        self.assertEqual(denied.status_code, 401)
        for payload in ({"ttl_seconds": 1}, {"ttl_seconds": True},
                        {"ttl_seconds": "900"}, {"role": "admin"}):
            rejected = await self.send("POST", "/sessions", json=payload)
            self.assertEqual(rejected.status_code, 422)

        s = await self.create()
        route = "/sessions/" + s["session_id"]
        for payload in (
            {"source": "/status"},
            {"source": "/status", "expected_version": False},
            {"source": "/status", "expected_version": -1},
            {"source": "/status", "expected_version": 0, "program": "/etc/passwd"},
            {"source": "/boot", "expected_version": 0},
        ):
            failure = await self.send(
                "POST", route + "/execute", session_token=s["session_token"],
                json=payload,
            )
            self.assertEqual(failure.status_code, 422)
        unchanged = await self.send("GET", route, session_token=s["session_token"])
        self.assertEqual(unchanged.json()["version"], 0)

    async def test_capabilities_are_exactly_backed_by_real_routes(self):
        cap = await self.send("GET", "/nbos/v1/capabilities")
        self.assertEqual(cap.status_code, 200)
        self.assertTrue(cap.json()["reference_sessions"]["available"])
        self.assertEqual(cap.json()["reference_sessions"]["storage"],
                         "process_memory_only")
        self.assertEqual(cap.json()["reference_sessions"]["mutation_audit"], "none")
        self.assertEqual(cap.json()["reference_sessions"]["max_active"], 32)
        self.assertEqual(cap.json()["reference_sessions"]["ttl_seconds_max"], 900)
        operations = cap.json()["operations"]
        for method, route in (
            ("POST", "/sessions"),
            ("GET", "/sessions/*"),
            ("POST", "/sessions/*/execute"),
            ("DELETE", "/sessions/*"),
        ):
            self.assertIn(method + " " + route, operations)
        schema = await self.send("GET", "/openapi.json")
        self.assertEqual(schema.status_code, 200)
        defined = schema.json()["paths"]
        self.assertIn("/sessions", defined)
        self.assertIn("/sessions/{session_id}", defined)
        self.assertIn("/sessions/{session_id}/execute", defined)


if __name__ == "__main__":
    unittest.main()
