import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import AuditIntegrityError, append_audit, verify_audit

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class ExpiryAllocationRollbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_pruning_and_allocation_commit_together(self):
        clock=[1000]
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path,clock=lambda:clock[0])
            lease=await store.create(30)
            clock[0]=1031
            def fail_create(db,sid,action,version,timestamp):
                if action=="create":
                    raise AuditIntegrityError("injected")
                return append_audit(db,sid,action,version,timestamp)
            with patch("gateway.nbos_sqlite_sessions.append_audit",side_effect=fail_create):
                with self.assertRaises(AuditIntegrityError):
                    await store.create(30)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("SELECT session_id FROM reference_sessions").fetchall(),
                                 [(lease["session_id"],)])
                self.assertEqual(verify_audit(db)["events"],1)
            await store.create(30)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual([row[0] for row in db.execute("SELECT action FROM reference_audit ORDER BY seq")],
                                 ["create","expire","create"])
                self.assertEqual(verify_audit(db)["events"],3)
