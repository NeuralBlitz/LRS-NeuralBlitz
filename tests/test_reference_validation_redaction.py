import os
import unittest
from unittest.mock import patch
import httpx
from gateway.nbos_reference import app

class ValidationRedactionTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_json_and_wrong_shape_do_not_echo_input(self):
        with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":"a"*43},clear=True):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",
                    headers={"Authorization":"Bearer "+"a"*43,"Content-Type":"application/json"}) as client:
                for body in (b'["private-marker"]',b'{"private-marker":'):
                    response=await client.post("/execute",content=body)
                    self.assertEqual(response.status_code,422)
                    self.assertNotIn("private-marker",response.text)
                    self.assertEqual(response.json()["error"]["code"],"invalid_request")
