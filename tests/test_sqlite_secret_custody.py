import hashlib
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SQLiteSecretCustodyTests(unittest.IsolatedAsyncioTestCase):
    async def test_plaintext_secret_is_not_written(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"db"
            store=SQLiteSessionStore(str(path))
            lease=await store.create(owner="alpha")
            token=lease["session_token"]
            await store.execute(lease["session_id"],token,"/status",0,dict,owner="alpha")
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT secret_digest FROM reference_sessions").fetchone()[0],
                                 hashlib.sha256(token.encode("ascii")).digest())
                self.assertNotIn(token,str(db.execute("SELECT * FROM reference_audit").fetchall()))
                for suffix in ("","-wal"):
                    file=Path(str(path)+suffix)
                    if file.exists():
                        self.assertNotIn(token.encode("ascii"),file.read_bytes())
