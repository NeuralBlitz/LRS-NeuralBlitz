import asyncio
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from gateway.nbos_sessions import SessionStore,SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

class CASParityTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self,store):
        record=await store.create(owner="alpha")
        sid,secret=record["session_id"],record["session_token"]
        await store.execute(sid,secret,"/local.set --name=x --value=0",0,dict,owner="alpha")
        results=await asyncio.gather(*(store.execute(sid,secret,"/local.add --name=x --value=1",1,dict,
                                      owner="alpha") for _ in range(8)),return_exceptions=True)
        self.assertEqual(sum(isinstance(result,dict) for result in results),1)
        failures=[result for result in results if isinstance(result,SessionFault)]
        self.assertEqual(len(failures),7)
        self.assertTrue(all((e.status,e.code)==(409,"session_version_conflict") for e in failures))
        final=await store.inspect(sid,secret,owner="alpha")
        self.assertEqual((final["version"],final["registers"]),(2,{"x":1}))

    async def test_memory(self):
        await self.exercise(SessionStore())

    @unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
    async def test_sqlite(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            await self.exercise(SQLiteSessionStore(path))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(verify_audit(db)["events"],3)
