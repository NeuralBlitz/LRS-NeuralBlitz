import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class DatabaseRecreationTests(unittest.IsolatedAsyncioTestCase):
    async def test_missing_database_not_recreated(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"db?local#state"
            store=SQLiteSessionStore(str(path))
            await store.create()
            path.unlink()
            with self.assertRaises(sqlite3.OperationalError):
                store._connect()
            self.assertFalse(path.exists())
