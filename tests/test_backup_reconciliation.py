import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import AuditIntegrityError

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class BackupReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_divergent_version_prevents_backup_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"source").mkdir(mode=0o700)
            (root/"backup").mkdir(mode=0o700)
            source=root/"source"/"db"
            dest=root/"backup"/"db"
            store=SQLiteSessionStore(str(source))
            await store.create()
            with closing(sqlite3.connect(source)) as db:
                db.execute("UPDATE reference_sessions SET version=99")
                db.commit()
            with self.assertRaises(AuditIntegrityError):
                backup(str(source),str(dest))
            self.assertFalse(dest.exists())
