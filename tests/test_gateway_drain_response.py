import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class GatewayDrainResponseTests(unittest.IsolatedAsyncioTestCase):
    async def test_drain_refuses_protected_request_before_read(self):
        async def app(*args):
            self.fail("unexpected dispatch")
        async def receive():
            self.fail("unexpected read")
        sent=[]
        async def send(message):
            sent.append(message)
        token="a"*43
        middleware=GatewayAuthMiddleware(app)
        middleware._admission.begin_drain()
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":token},clear=True):
            await middleware({"type":"http","path":"/status","method":"GET",
                "headers":[(b"authorization",("Bearer "+token).encode())]},receive,send)
        self.assertEqual(sent[0]["status"],503)
        self.assertIn((b"retry-after",b"1"),sent[0]["headers"])
