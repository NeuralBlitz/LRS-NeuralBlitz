import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class ScopedRequiredTests(unittest.IsolatedAsyncioTestCase):
    async def test_no_downgrade(self):
        token = "a" * 43
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
        async def receive():
            return {"type": "http.request", "body": b""}
        for flag, expected in (("0", 200), ("1", 503), ("bad", 503)):
            sent = []
            async def send(message):
                sent.append(message)
            with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": token,
                    "LRS_GATEWAY_SCOPED_AUTH_REQUIRED": flag}, clear=True):
                await GatewayAuthMiddleware(app)({"type": "http", "method": "GET",
                    "path": "/status", "headers": [(b"authorization", ("Bearer "+token).encode())]},
                    receive, send)
            self.assertEqual(sent[0]["status"], expected)
