import sqlite3
import unittest
from contextlib import closing
from gateway.nbos_sqlite_audit import init_audit,append_audit,AuditIntegrityError
from gateway.audit_reconcile import reconcile

class ReconcileImportBoundaryTests(unittest.TestCase):
    def test_import_after_normal_event_rejected(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            init_audit(db)
            db.execute("BEGIN IMMEDIATE")
            for identifier,action in (("a"*24,"create"),("b"*24,"import_existing")):
                db.execute("INSERT INTO reference_sessions VALUES (?,0)",(identifier,))
                append_audit(db,identifier,action,0,1)
            db.commit()
            with self.assertRaisesRegex(AuditIntegrityError,"import boundary"):
                reconcile(db)
