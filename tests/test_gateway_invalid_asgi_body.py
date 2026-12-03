import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class InvalidASGIBodyTests(unittest.IsolatedAsyncioTestCase):
    async def test_nonbytes_body_and_nonboolean_continuation(self):
        async def app(*args):
            self.fail("invalid body dispatched")
        middleware=GatewayAuthMiddleware(app)
        for body,more in (("text",False),(None,False),(b"",1)):
            sent=[]
            async def send(message):
                sent.append(message)
            async def receive():
                return {"type":"http.request","body":body,"more_body":more}
            with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":"a"*43},clear=True):
                await middleware({"type":"http","path":"/execute","method":"POST",
                    "headers":[(b"authorization",b"Bearer "+b"a"*43)]},receive,send)
            self.assertEqual(sent[0]["status"],400)
            self.assertEqual(middleware._admission.snapshot()["active"],0)
