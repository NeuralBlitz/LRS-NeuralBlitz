import os
import unittest
from unittest.mock import patch
from gateway.security import GatewayAuthMiddleware

class MountedHomeTests(unittest.IsolatedAsyncioTestCase):
    async def test_mounted_home_not_public(self):
        async def app(scope,receive,send):
            await send({"type":"http.response.start","status":200,"headers":[]})
        async def receive():
            self.fail("unexpected body read")
        for root,expected in (("",200),("/mounted",503)):
            sent=[]
            async def send(message):
                sent.append(message)
            with patch.dict(os.environ,{},clear=True):
                await GatewayAuthMiddleware(app)({"type":"http","method":"GET","path":"/","root_path":root,"headers":[]},receive,send)
            self.assertEqual(sent[0]["status"],expected)
