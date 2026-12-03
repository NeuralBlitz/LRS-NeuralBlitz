import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch
from gateway.nbos_sqlite_audit import init_audit, AuditCapacityError

class AuditImportBoundTests(unittest.TestCase):
    def test_excess_import_rolls_back_schema_and_journal(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            db.executemany("INSERT INTO reference_sessions VALUES (?,0)",[("a"*24,),("b"*24,),("c"*24,)])
            with patch("gateway.nbos_sqlite_audit.AUDIT_LIMIT",2):
                with self.assertRaises(AuditCapacityError):
                    init_audit(db)
            self.assertFalse(db.in_transaction)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],0)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='reference_audit'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM reference_sessions").fetchone()[0],3)
