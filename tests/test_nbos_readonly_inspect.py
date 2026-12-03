import os
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_audit import verify_audit

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class ReadonlyInspectTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_during_writer_and_no_expiry_mutation(self):
        clock=[1000]
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"state")
            store=SQLiteSessionStore(path,clock=lambda:clock[0])
            session=await store.create(30)
            sid,secret=session["session_id"],session["session_token"]
            with closing(sqlite3.connect(path,isolation_level=None)) as writer:
                writer.execute("BEGIN IMMEDIATE")
                self.assertEqual((await store.inspect(sid,secret))["version"],0)
                writer.rollback()
                clock[0]+=31
                with self.assertRaises(SessionFault):
                    await store.inspect(sid,secret)
                self.assertEqual(verify_audit(writer)["events"],1)
                self.assertEqual(writer.execute("SELECT count(*) FROM reference_sessions").fetchone()[0],1)
