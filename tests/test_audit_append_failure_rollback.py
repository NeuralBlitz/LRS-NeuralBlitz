import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import AuditIntegrityError, verify_audit

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class AuditFailureRollbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_failure_after_update_rolls_back_registers_and_version(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            lease=await store.create()
            sid,token=lease["session_id"],lease["session_token"]
            with patch("gateway.nbos_sqlite_sessions.append_audit",
                       side_effect=AuditIntegrityError("injected failure")):
                with self.assertRaises(AuditIntegrityError):
                    await store.execute(sid,token,"/local.set --name=x --value=9",0,dict)
            state=await store.inspect(sid,token)
            self.assertEqual((state["version"],state["registers"]),(0,{}))
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(verify_audit(db)["events"],1)
