import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SQLiteClockValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_clock_cannot_allocate_or_mutate_journal(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            clock=[1000]
            store=SQLiteSessionStore(path,clock=lambda:clock[0])
            for value in (float("nan"),float("inf"),-1,"bad"):
                clock[0]=value
                with self.assertRaisesRegex(RuntimeError,"clock"):
                    await store.create()
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM reference_sessions").fetchone()[0],0)
                self.assertEqual(verify_audit(db)["events"],0)
