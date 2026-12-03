import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from gateway.storage_diagnostic import inspect_schema
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class StorageDiagnosticTests(unittest.TestCase):
    def test_initialized_schema_and_missing_column(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path,isolation_level=None)) as db:
                self.assertEqual(inspect_schema(db),{"ok":True,"schema_version":2})
                db.execute("DROP INDEX idx_reference_session_owner")
                db.execute("ALTER TABLE reference_sessions DROP COLUMN owner")
                with self.assertRaisesRegex(ValueError,"column"):
                    inspect_schema(db)
                self.assertFalse(db.in_transaction)
