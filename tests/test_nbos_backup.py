import os
from pathlib import Path
import sqlite3
from contextlib import closing
import tempfile
import unittest
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import verify_audit

@unittest.skipUnless(hasattr(os, "getuid"), "POSIX required")
class BackupTests(unittest.IsolatedAsyncioTestCase):
    async def test_consistent_backup_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/"db").mkdir(mode=0o700)
            (root/"backup").mkdir(mode=0o700)
            source, dest = root/"db"/"state", root/"backup"/"state"
            store = SQLiteSessionStore(str(source))
            await store.create()
            result = backup(str(source), str(dest))
            self.assertEqual(result["events"], 1)
            with closing(sqlite3.connect(dest)) as db:
                self.assertEqual(verify_audit(db)["head_hash"], result["head_hash"])
                self.assertEqual(db.execute("SELECT count(*) FROM reference_sessions").fetchone()[0], 1)
            with self.assertRaises(FileExistsError):
                backup(str(source), str(dest))
