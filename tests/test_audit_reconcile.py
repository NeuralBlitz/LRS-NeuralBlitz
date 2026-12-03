import sqlite3
from contextlib import closing
import unittest
from gateway.nbos_sqlite_audit import init_audit, append_audit, AuditIntegrityError
from gateway.audit_reconcile import reconcile

class AuditReconcileTests(unittest.TestCase):
    def test_missing_or_divergent_live_row_rejected(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT PRIMARY KEY, version INTEGER)")
            init_audit(db)
            db.execute("BEGIN")
            db.execute("INSERT INTO reference_sessions VALUES (?,0)",("a"*24,))
            append_audit(db,"a"*24,"create",0,1)
            db.commit()
            self.assertEqual(reconcile(db)["active_sessions"],1)
            db.execute("UPDATE reference_sessions SET version=4")
            with self.assertRaises(AuditIntegrityError):
                reconcile(db)
            db.execute("DELETE FROM reference_sessions")
            with self.assertRaises(AuditIntegrityError):
                reconcile(db)
