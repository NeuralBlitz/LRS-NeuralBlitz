import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class DigestShapeTests(unittest.IsolatedAsyncioTestCase):
    async def test_text_digest_is_not_accepted_as_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            lease=await store.create(owner="alpha")
            with closing(sqlite3.connect(path)) as db:
                db.execute("UPDATE reference_sessions SET secret_digest=?",("x"*32,))
                db.commit()
            with self.assertRaisesRegex(RuntimeError,"credential digest"):
                await store.inspect(lease["session_id"],lease["session_token"],owner="alpha")
            with self.assertRaises(SessionFault) as denied:
                await store.inspect(lease["session_id"],lease["session_token"],owner="beta")
            self.assertEqual(denied.exception.status,404)
