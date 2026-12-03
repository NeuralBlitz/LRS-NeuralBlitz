import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sessions import SessionStore
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

class ProviderFailureTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,store):
        lease=await store.create()
        sid,token=lease["session_id"],lease["session_token"]
        def fail():
            raise RuntimeError("injected status failure")
        with self.assertRaisesRegex(RuntimeError,"injected status failure"):
            await store.execute(sid,token,"/local.set --name=x --value=9\n/status",0,fail)
        state=await store.inspect(sid,token)
        self.assertEqual((state["version"],state["registers"]),(0,{}))

    async def test_memory(self):
        await self.exercise(SessionStore())

    @unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
    async def test_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            await self.exercise(SQLiteSessionStore(path))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(verify_audit(db)["events"],1)
