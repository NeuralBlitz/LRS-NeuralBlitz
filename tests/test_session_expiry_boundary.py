import os
import tempfile
import unittest
from pathlib import Path
from gateway.nbos_sessions import SessionStore,SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

class ExpiryBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,store,clock):
        lease=await store.create(30,owner="alpha")
        sid,token=lease["session_id"],lease["session_token"]
        clock[0]=1029.99
        self.assertEqual((await store.inspect(sid,token,owner="alpha"))["expires_in_seconds"],1)
        clock[0]=1030
        for call in (lambda:store.inspect(sid,token,owner="alpha"),
                     lambda:store.execute(sid,token,"/status",0,dict,owner="alpha"),
                     lambda:store.revoke(sid,token,owner="alpha")):
            with self.assertRaises(SessionFault) as denied:
                await call()
            self.assertEqual((denied.exception.status,denied.exception.code),(404,"session_unavailable"))

    async def test_memory(self):
        clock=[1000]
        await self.exercise(SessionStore(clock=lambda:clock[0]),clock)

    @unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
    async def test_sqlite(self):
        clock=[1000]
        with tempfile.TemporaryDirectory() as directory:
            await self.exercise(SQLiteSessionStore(str(Path(directory)/"db"),clock=lambda:clock[0]),clock)
