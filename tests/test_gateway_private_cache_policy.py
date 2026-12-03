import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class PrivateCacheTests(unittest.IsolatedAsyncioTestCase):
    async def test_protected_response_replaces_conflicting_cache_headers(self):
        async def app(scope,receive,send):
            await send({"type":"http.response.start","status":200,
                "headers":[(b"cache-control",b"public"),(b"x-test",b"preserved")]})
            await send({"type":"http.response.body","body":b""})
        async def receive():
            return {"type":"http.request","body":b""}
        token="a"*43
        sent=[]
        async def send(message):
            sent.append(message)
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":token},clear=True):
            await GatewayAuthMiddleware(app)({"type":"http","path":"/status","method":"GET",
                "headers":[(b"authorization",("Bearer "+token).encode())]},receive,send)
        self.assertEqual([v for k,v in sent[0]["headers"] if k.lower()==b"cache-control"],[b"no-store"])
        self.assertIn((b"x-test",b"preserved"),sent[0]["headers"])
