"""Scoped service identity and middleware authorization regression."""
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from gateway.security import GatewayAuthMiddleware
from gateway.service_identity import (
    REGISTRY_ENV, PRINCIPAL_SCOPE_KEY, authenticate_service, parse_registry,
    permits, required_capability,
)

TOKEN = "a" * 43
OTHER = "b" * 43
LEGACY = "c" * 43
SID = "d" * 24


def entry(token=TOKEN, capabilities=("status",)):
    return {"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "capabilities": list(capabilities)}


class RegistryTests(unittest.TestCase):
    def test_principal_and_explicit_capabilities(self):
        records = parse_registry(json.dumps({"monitor": entry()}))
        principal = authenticate_service(records, [("Bearer " + TOKEN).encode()])
        self.assertEqual(principal.service_id, "monitor")
        self.assertTrue(permits(principal, "GET", "/status"))
        self.assertFalse(permits(principal, "POST", "/execute"))
        self.assertFalse(permits(principal, "GET", "/unknown"))
        self.assertFalse(permits(principal, "HEAD", "/status"))
        self.assertIsNone(authenticate_service(records, [("Bearer " + OTHER).encode()]))
        self.assertIsNone(authenticate_service(records, [("Bearer " + TOKEN).encode()] * 2))

    def test_registry_rejects_ambiguous_or_invalid_entries(self):
        for data in ({}, {"INVALID": entry()}, {"a": entry(), "b": entry()},
                     {"a": entry(capabilities=("status", "status"))},
                     {"a": entry(capabilities=("*",))},
                     {"a": {"token_sha256": "x" * 64, "capabilities": []}},
                     {"a": {**entry(), "extra": True}}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse_registry(json.dumps(data))
        with self.assertRaises(ValueError):
            parse_registry('{"a":{},"a":{}}')

    def test_session_paths_require_distinct_capabilities(self):
        self.assertEqual(required_capability("GET", "/sessions/" + SID), "session.read")
        self.assertEqual(required_capability("POST", "/sessions/" + SID + "/execute"), "session.execute")
        self.assertEqual(required_capability("DELETE", "/sessions/" + SID), "session.revoke")
        self.assertIsNone(required_capability("POST", "/sessions/" + SID))
        self.assertIsNone(required_capability("GET", "/sessions/" + SID + "/execute"))
        self.assertIsNone(required_capability("GET", "/sessions/invalid"))
        self.assertIsNone(required_capability("GET", "/status/"))


class ScopedMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def dispatch(self, method="GET", path="/status", token=TOKEN,
                       registry=None, root_path="", scope_type="http"):
        calls, sent, reads = [], [], []
        async def app(scope, receive, send):
            calls.append(scope)
            await send({"type": "http.response.start", "status": 200, "headers": []})
        async def receive():
            reads.append(True)
            return {"type": "http.request", "body": b"", "more_body": False}
        async def send(message):
            sent.append(message)
        scope = {"type": scope_type, "method": method, "path": path,
                 "root_path": root_path,
                 "headers": [(b"authorization", ("Bearer " + token).encode())]}
        env = {"LRS_GATEWAY_API_TOKEN": LEGACY}
        if registry is not None:
            env[REGISTRY_ENV] = registry
        with patch.dict(os.environ, env, clear=True):
            await GatewayAuthMiddleware(app)(scope, receive, send)
        return sent[0].get("status", sent[0].get("code")), calls, reads

    async def test_scoped_identity_and_legacy_compatibility(self):
        registry = json.dumps({"monitor": entry()})
        code, calls, reads = await self.dispatch(registry=registry)
        self.assertEqual(code, 200)
        self.assertEqual(calls[0][PRINCIPAL_SCOPE_KEY].service_id, "monitor")
        self.assertEqual(len(reads), 1)
        code, calls, _ = await self.dispatch(token=LEGACY)
        self.assertEqual(code, 200)
        self.assertNotIn(PRINCIPAL_SCOPE_KEY, calls[0])

    async def test_denial_before_read_and_no_legacy_fallback(self):
        registry = json.dumps({"monitor": entry()})
        self.assertEqual(await self.dispatch("POST", "/execute", registry=registry), (403, [], []))
        self.assertEqual(await self.dispatch(path="/unknown", registry=registry), (403, [], []))
        self.assertEqual(await self.dispatch(token=LEGACY, registry=registry), (401, [], []))
        self.assertEqual(await self.dispatch(token=LEGACY, registry=""), (503, [], []))
        self.assertEqual(await self.dispatch(root_path="/mount", registry=registry), (403, [], []))
        self.assertEqual(await self.dispatch(scope_type="websocket", registry=registry), (4403, [], []))

    async def test_public_homepage_remains_public(self):
        code, calls, reads = await self.dispatch(path="/", token=OTHER, registry="")
        self.assertEqual(code, 200)
        self.assertNotIn(PRINCIPAL_SCOPE_KEY, calls[0])
        self.assertEqual(reads, [])
