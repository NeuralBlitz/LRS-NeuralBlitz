import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sqlite_audit import AuditCapacityError,verify_audit

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class RevokeExhaustionTests(unittest.IsolatedAsyncioTestCase):
    async def test_audit_exhaustion_does_not_delete_session(self):
        with tempfile.TemporaryDirectory() as directory:
            path=str(Path(directory)/"db")
            store=SQLiteSessionStore(path)
            lease=await store.create(owner="alpha")
            sid,token=lease["session_id"],lease["session_token"]
            with patch("gateway.nbos_sqlite_sessions.append_audit",side_effect=AuditCapacityError("full")):
                with self.assertRaises(SessionFault) as caught:
                    await store.revoke(sid,token,owner="alpha")
            self.assertEqual((caught.exception.status,caught.exception.code),(507,"reference_audit_full"))
            self.assertEqual((await store.inspect(sid,token,owner="alpha"))["version"],0)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(verify_audit(db)["events"],1)
