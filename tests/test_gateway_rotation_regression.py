import hashlib
import json
import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware
from gateway.service_identity import PRINCIPAL_SCOPE_KEY, REGISTRY_ENV

class RotationRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_rotating_credential_revokes_old_bearer(self):
        old,new="a"*43,"b"*43
        def registry(token):
            return json.dumps({"monitor":{"token_sha256":hashlib.sha256(token.encode()).hexdigest(),
                                            "capabilities":["status"]}})
        principals=[]
        async def app(scope,receive,send):
            principals.append(scope[PRINCIPAL_SCOPE_KEY].service_id)
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b""})
        middleware=GatewayAuthMiddleware(app)
        async def request(token):
            sent=[]
            async def receive():
                return {"type":"http.request","body":b""}
            async def send(message):
                sent.append(message)
            await middleware({"type":"http","path":"/status","method":"GET",
                "headers":[(b"authorization",("Bearer "+token).encode())]},receive,send)
            return sent[0]["status"]
        with patch.dict(os.environ,{REGISTRY_ENV:registry(old),
                "LRS_GATEWAY_SCOPED_AUTH_REQUIRED":"1","LRS_GATEWAY_API_TOKEN":old},clear=True):
            self.assertEqual(await request(old),200)
            os.environ[REGISTRY_ENV]=registry(new)
            self.assertEqual(await request(old),401)
            self.assertEqual(await request(new),200)
            del os.environ[REGISTRY_ENV]
            self.assertEqual(await request(old),503)
        self.assertEqual(principals,["monitor","monitor"])
