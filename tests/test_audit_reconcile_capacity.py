import sqlite3
import unittest
from contextlib import closing
from gateway.nbos_sqlite_audit import init_audit,append_audit,AuditIntegrityError
from gateway.nbos_sessions import MAX_ACTIVE_SESSIONS
from gateway.audit_reconcile import reconcile

class ReconcileCapacityTests(unittest.TestCase):
    def test_impossible_live_count_rejected(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            init_audit(db)
            db.execute("BEGIN IMMEDIATE")
            for i in range(MAX_ACTIVE_SESSIONS+1):
                sid=f"{i:024d}"
                db.execute("INSERT INTO reference_sessions VALUES (?,0)",(sid,))
                append_audit(db,sid,"create",0,1)
            db.commit()
            with self.assertRaisesRegex(AuditIntegrityError,"capacity"):
                reconcile(db)
