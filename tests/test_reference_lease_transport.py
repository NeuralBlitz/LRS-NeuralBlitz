import os
import unittest
from unittest.mock import patch
import httpx
from gateway.nbos_reference import app
from gateway.nbos_sessions import SessionStore

class LeaseTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_secret_not_accepted_via_query_or_body(self):
        previous=app.state.session_store
        app.state.session_store=SessionStore()
        try:
            with patch.dict(os.environ,{"LRS_GATEWAY_API_TOKEN":"a"*43},clear=True):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://test",
                        headers={"Authorization":"Bearer "+"a"*43}) as client:
                    created=await client.post("/sessions",json={})
                    self.assertEqual(created.status_code,201)
                    lease=created.json()
                    path="/sessions/"+lease["session_id"]
                    token=lease["session_token"]
                    self.assertEqual((await client.get(path,params={"session_token":token})).status_code,404)
                    denied=await client.post(path+"/execute",json={"source":"/status","expected_version":0,
                                                                 "session_token":token})
                    self.assertEqual(denied.status_code,422)
                    valid=await client.get(path,headers={"X-NBOS-Session-Token":token})
                    self.assertEqual(valid.status_code,200)
                    self.assertEqual(valid.json()["version"],0)
        finally:
            app.state.session_store=previous
