import unittest
from gateway.nbos_sessions import SessionStore

class SessionResultIsolationTests(unittest.IsolatedAsyncioTestCase):
    async def test_result_mutation_cannot_modify_session(self):
        store=SessionStore()
        lease=await store.create()
        sid,secret=lease["session_id"],lease["session_token"]
        outcome=await store.execute(sid,secret,"/local.set --name=x --value=7",0,dict)
        outcome["final_locals"]["x"]=999
        read=await store.inspect(sid,secret)
        read["registers"]["x"]=888
        self.assertEqual((await store.inspect(sid,secret))["registers"],{"x":7})
