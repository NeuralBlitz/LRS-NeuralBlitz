import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sqlite_audit import AuditIntegrityError
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
class MissingSessionTableTests(unittest.TestCase):
    def test_initialized_table_not_silently_recreated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "db.sqlite")
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                db.execute("DROP TABLE reference_sessions")
                db.commit()
            with self.assertRaisesRegex(AuditIntegrityError, "session table missing"):
                SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='reference_sessions'").fetchone())
