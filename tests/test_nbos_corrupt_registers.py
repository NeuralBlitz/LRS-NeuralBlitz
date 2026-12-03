import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class CorruptRegistersTests(unittest.IsolatedAsyncioTestCase):
    async def test_inspect_rejects_invalid_register_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            session=await store.create()
            for raw in ('{"x":true}','{"UPPER":1}','{"x":1000001}','{"x":[]}','[]'):
                with closing(sqlite3.connect(path)) as db:
                    db.execute("UPDATE reference_sessions SET registers_json=?",(raw,))
                    db.commit()
                with self.assertRaisesRegex(RuntimeError,"Corrupt SQLite"):
                    await store.inspect(session["session_id"],session["session_token"])
