import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware
from gateway.request_admission import RequestAdmission

class SendFailureRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_transport_failure_does_not_leak_admission(self):
        async def app(scope,receive,send):
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b""})
        middleware=GatewayAuthMiddleware(app)
        middleware._admission=RequestAdmission(1,1)
        scope={"type":"http","method":"GET","path":"/status",
               "headers":[(b"authorization",b"Bearer "+b"a"*43)]}
        async def receive():
            return {"type":"http.request","body":b""}
        async def fail(message):
            raise RuntimeError("transport")
        sent=[]
        async def send(message):
            sent.append(message)
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":"a"*43},clear=True):
            with self.assertRaisesRegex(RuntimeError,"transport"):
                await middleware(scope,receive,fail)
            self.assertEqual(middleware._admission.snapshot()["active"],0)
            await middleware(scope,receive,send)
        self.assertEqual(sent[0]["status"],200)
        self.assertEqual(middleware._telemetry.snapshot()["outcomes"]["error"],1)
        self.assertEqual(middleware._telemetry.snapshot()["active"],0)
