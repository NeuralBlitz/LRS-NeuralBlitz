"""Integration coverage for correlation across gateway rejection and success."""
import os
import unittest
from unittest.mock import patch

from gateway.request_admission import RequestAdmission
from gateway.security import GatewayAuthMiddleware

TOKEN = "test-only-gateway-telemetry-token-0123456789"


class GatewayTelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_rejections_and_success_have_distinct_correlation_ids(self):
        calls = []

        async def app(scope, receive, send):
            calls.append(scope["path"])
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})

        with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": TOKEN}, clear=True):
            middleware = GatewayAuthMiddleware(app)
            middleware._admission = RequestAdmission(total=1, per_service=1)

            async def request(token, length=b"0"):
                sent = []
                scope = {"type": "http", "path": "/status", "method": "GET",
                         "headers": [(b"authorization", ("Bearer " + token).encode()),
                                     (b"content-length", length),
                                     (b"x-request-id", b"untrusted")]}
                async def receive():
                    return {"type": "http.request", "body": b"", "more_body": False}
                async def send(message):
                    sent.append(message)
                await middleware(scope, receive, send)
                start = sent[0]
                ids = [v for k, v in start["headers"] if k.lower() == b"x-request-id"]
                self.assertEqual(len(ids), 1)
                self.assertRegex(ids[0].decode(), r"^[0-9a-f]{32}$")
                return start["status"], ids[0]

            unauthorized = await request("wrong")
            malformed = await request(TOKEN, b"+1")
            with middleware._admission.admit(None):
                overloaded = await request(TOKEN)
            successful = await request(TOKEN)

        results = [unauthorized, malformed, overloaded, successful]
        self.assertEqual([status for status, _ in results], [401, 400, 429, 200])
        self.assertEqual(len({rid for _, rid in results}), 4)
        self.assertEqual(calls, ["/status"])
        snapshot = middleware._telemetry.snapshot()
        self.assertEqual(snapshot["active"], 0)
        self.assertEqual(snapshot["status_classes"]["4xx"], 3)
        self.assertEqual(snapshot["status_classes"]["2xx"], 1)
        self.assertEqual(snapshot["outcomes"]["completed"], 4)
