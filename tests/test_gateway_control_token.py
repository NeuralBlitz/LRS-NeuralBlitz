import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class ControlTokenTests(unittest.IsolatedAsyncioTestCase):
    async def test_unusable_configured_tokens_fail_closed(self):
        async def app(*args):
            self.fail("Invalid token dispatched")
        async def receive():
            self.fail("Invalid token read a body")
        for char in ("\x00","\x01","\x7f","\n"," "):
            token="a"*43+char
            sent=[]
            async def send(message):
                sent.append(message)
            with patch("gateway.security.os.environ", {"LRS_GATEWAY_API_TOKEN": token}):
                await GatewayAuthMiddleware(app)({"type":"http","path":"/status","method":"GET",
                    "headers":[(b"authorization",("Bearer "+token).encode())]},receive,send)
            self.assertEqual(sent[0]["status"],503)
