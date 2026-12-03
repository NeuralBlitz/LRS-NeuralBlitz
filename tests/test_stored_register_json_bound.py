import os
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class StoredRegisterBoundTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_and_oversized_objects_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            session=await store.create()
            for raw in ('{"x":1,"x":2}'," "*1025+"{}", "["*1000):
                with closing(sqlite3.connect(path)) as db:
                    db.execute("UPDATE reference_sessions SET registers_json=?",(raw,))
                    db.commit()
                with self.assertRaisesRegex(RuntimeError,"Corrupt SQLite"):
                    await store.inspect(session["session_id"],session["session_token"])
