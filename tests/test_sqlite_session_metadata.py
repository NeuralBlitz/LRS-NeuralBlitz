import os
import sqlite3
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SessionMetadataTests(unittest.IsolatedAsyncioTestCase):
    async def test_fractional_version_and_infinite_expiry_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            record=await store.create()
            for version,expiry in ((0.5,9999999999.0),(0,float("inf"))):
                with closing(sqlite3.connect(path)) as db:
                    db.execute("UPDATE reference_sessions SET version=?,expires_at=?",(version,expiry))
                    db.commit()
                with self.assertRaisesRegex(RuntimeError,"session metadata"):
                    await store.inspect(record["session_id"],record["session_token"])
