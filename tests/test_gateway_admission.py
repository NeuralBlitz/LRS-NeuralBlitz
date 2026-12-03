"""Direct ASGI request admission integration regressions."""
import asyncio
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from gateway.request_admission import RequestAdmission
from gateway.security import GatewayAuthMiddleware
from gateway.service_identity import REGISTRY_ENV

ALPHA = "a" * 43
BETA = "b" * 43


class GatewayAdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_saturation_rejects_before_body_and_releases_on_cancellation(self):
        entered = asyncio.Event()
        blocked = asyncio.Event()

        async def app(scope, receive, send):
            await receive()
            if scope["headers"][0][1].endswith(ALPHA.encode()):
                entered.set()
                await blocked.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        middleware = GatewayAuthMiddleware(app)
        middleware._admission = RequestAdmission(total=2, per_service=1)

        async def request(token, method="GET", path="/status"):
            reads, sent = [], []
            scope = {"type": "http", "method": method, "path": path,
                     "headers": [(b"authorization", ("Bearer " + token).encode())]}

            async def receive():
                reads.append(True)
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            await middleware(scope, receive, send)
            return sent[0], len(reads)

        registry = json.dumps({
            name: {"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                   "capabilities": ["status"]}
            for name, token in (("alpha", ALPHA), ("beta", BETA))
        })
        with patch.dict(os.environ, {REGISTRY_ENV: registry}, clear=True):
            first = asyncio.create_task(request(ALPHA))
            try:
                await asyncio.wait_for(entered.wait(), timeout=2)
                rejected, reads = await request(ALPHA)
                self.assertEqual((rejected["status"], reads), (429, 0))
                self.assertIn((b"retry-after", b"1"), rejected["headers"])
                denied, reads = await request(ALPHA, method="POST", path="/execute")
                self.assertEqual((denied["status"], reads), (403, 0))
                invalid, reads = await request("x" * 43)
                self.assertEqual((invalid["status"], reads), (401, 0))
                accepted, reads = await request(BETA)
                self.assertEqual((accepted["status"], reads), (200, 1))
            finally:
                first.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await first
            blocked.set()
            accepted, reads = await request(ALPHA)
            self.assertEqual((accepted["status"], reads), (200, 1))

    async def test_malformed_body_does_not_leak_capacity(self):
        async def app(scope, receive, send):
            await receive()
            await send({"type": "http.response.start", "status": 200, "headers": []})

        middleware = GatewayAuthMiddleware(app)
        middleware._admission = RequestAdmission(total=1, per_service=1)

        async def request(length):
            sent = []
            scope = {"type": "http", "method": "POST", "path": "/test",
                     "headers": [(b"authorization", ("Bearer " + ALPHA).encode()),
                                 (b"content-length", length)]}

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(message):
                sent.append(message)

            await middleware(scope, receive, send)
            return sent[0]["status"]

        with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": ALPHA}, clear=True):
            self.assertEqual(await request(b"+1"), 400)
            self.assertEqual(await request(b"1"), 400)
            self.assertEqual(await request(b"0"), 200)
