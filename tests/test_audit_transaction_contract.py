import sqlite3
import unittest
from contextlib import closing
from gateway.nbos_sqlite_audit import init_audit, append_audit, verify_audit, AuditIntegrityError

class AuditTransactionContractTests(unittest.TestCase):
    def test_append_requires_transaction_and_rollback_removes_event(self):
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT, version INTEGER)")
            init_audit(db)
            with self.assertRaises(AuditIntegrityError):
                append_audit(db, "a"*24, "create", 0, 1)
            db.execute("BEGIN IMMEDIATE")
            append_audit(db, "a"*24, "create", 0, 1)
            db.rollback()
            self.assertEqual(verify_audit(db)["events"], 0)
            db.execute("BEGIN IMMEDIATE")
            append_audit(db, "a"*24, "create", 0, 1)
            db.commit()
            self.assertEqual(verify_audit(db)["events"], 1)
