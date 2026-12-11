import sqlite3
import unittest
from contextlib import closing
from gateway.audit_capacity import capacity,AUDIT_LIMIT
from gateway.nbos_sqlite_audit import init_audit,append_audit,AuditIntegrityError

class AuditCapacityReportTests(unittest.TestCase):
    def test_verified_counts_and_corruption(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            init_audit(db)
            db.execute("BEGIN IMMEDIATE")
            append_audit(db,"a"*24,"create",0,1)
            db.commit()
            self.assertEqual(capacity(db),{"events":1,"limit":AUDIT_LIMIT,
                "remaining":AUDIT_LIMIT-1,"utilization":1/AUDIT_LIMIT})
            db.execute("UPDATE reference_audit SET entry_hash='bad'")
            with self.assertRaises(AuditIntegrityError):
                capacity(db)
            self.assertFalse(db.in_transaction)
