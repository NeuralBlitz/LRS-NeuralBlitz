import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware
from gateway.service_identity import PRINCIPAL_SCOPE_KEY

class ReservedScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_legacy_and_public_scope_cannot_inherit_principal(self):
        async def app(scope,receive,send):
            self.assertNotIn(PRINCIPAL_SCOPE_KEY,scope)
            await send({"type":"http.response.start","status":200,"headers":[]})
        async def receive():
            return {"type":"http.request","body":b""}
        async def send(message):
            pass
        token="a"*43
        for path in ("/","/status"):
            scope={"type":"http","path":path,"method":"GET",PRINCIPAL_SCOPE_KEY:"stale",
                "headers":[(b"authorization",("Bearer "+token).encode())]}
            with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":token},clear=True):
                await GatewayAuthMiddleware(app)(scope,receive,send)
            self.assertEqual(scope[PRINCIPAL_SCOPE_KEY],"stale")
