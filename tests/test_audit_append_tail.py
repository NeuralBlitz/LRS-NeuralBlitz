import sqlite3
import unittest
from contextlib import closing
from gateway.nbos_sqlite_audit import init_audit,append_audit,AuditIntegrityError

class AuditAppendTailTests(unittest.TestCase):
    def test_malformed_tail_is_not_extended(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            init_audit(db)
            db.execute("BEGIN IMMEDIATE")
            append_audit(db,"a"*24,"create",0,1)
            db.commit()
            db.execute("UPDATE reference_audit SET entry_hash='invalid'")
            db.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(AuditIntegrityError,"tail"):
                append_audit(db,"b"*24,"create",0,2)
            db.rollback()
            self.assertEqual(db.execute("SELECT count(*) FROM reference_audit").fetchone()[0],1)
