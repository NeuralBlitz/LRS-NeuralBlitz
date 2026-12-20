import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock
from gateway.nbcl_subset import SubsetSyntaxError
from gateway.nbos_sessions import SessionStore
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

class ProgramAtomicityTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,store):
        record=await store.create()
        sid,token=record["session_id"],record["session_token"]
        provider=Mock(return_value={})
        with self.assertRaises(SubsetSyntaxError):
            await store.execute(sid,token,"/status\n/local.set --name=x --value=7\n/local.get --name=missing",0,provider)
        provider.assert_not_called()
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
