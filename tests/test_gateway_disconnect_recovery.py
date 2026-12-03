import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware
from gateway.request_admission import RequestAdmission

class DisconnectRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_during_collection_releases_capacity(self):
        calls=[]
        async def app(scope,receive,send):
            calls.append(await receive())
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b""})
        middleware=GatewayAuthMiddleware(app)
        middleware._admission=RequestAdmission(1,1)
        scope={"type":"http","method":"POST","path":"/execute",
               "headers":[(b"authorization",b"Bearer "+b"a"*43)]}
        sent=[]
        async def send(message):
            sent.append(message)
        messages=iter([{"type":"http.request","body":b"partial","more_body":True},{"type":"http.disconnect"}])
        async def disconnect():
            return next(messages)
        async def valid():
            return {"type":"http.request","body":b"{}","more_body":False}
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":"a"*43},clear=True):
            await middleware(scope,disconnect,send)
            self.assertEqual((calls,sent),([],[]))
            self.assertEqual(middleware._admission.snapshot()["active"],0)
            await middleware(scope,valid,send)
        self.assertEqual(sent[0]["status"],200)
        self.assertEqual(len(calls),1)
        self.assertEqual(middleware._admission.snapshot()["active"],0)
