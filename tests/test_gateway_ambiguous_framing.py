import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class AmbiguousFramingTests(unittest.IsolatedAsyncioTestCase):
    async def test_length_and_transfer_encoding_rejected_before_read(self):
        token="a"*43
        async def app(*args):
            self.fail("Ambiguous request dispatched")
        async def receive():
            self.fail("Ambiguous request body read")
        sent=[]
        async def send(message):
            sent.append(message)
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":token},clear=True):
            await GatewayAuthMiddleware(app)({"type":"http","method":"POST","path":"/status",
                "headers":[(b"authorization",("Bearer "+token).encode()),
                           (b"content-length",b"0"),(b"transfer-encoding",b"chunked")]},receive,send)
        self.assertEqual(sent[0]["status"],400)
