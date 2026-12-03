import sqlite3
import unittest
from contextlib import closing
from gateway.nbos_sqlite_audit import init_audit,append_audit,verify_audit

class AuditIdentifierTests(unittest.TestCase):
    def test_invalid_ids_do_not_append(self):
        with closing(sqlite3.connect(":memory:",isolation_level=None)) as db:
            db.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
            init_audit(db)
            db.execute("BEGIN IMMEDIATE")
            for sid in (None,1,"a"*23,"a"*25,"é"*24,"/"*24):
                with self.assertRaises(ValueError):
                    append_audit(db,sid,"create",0,1)
            self.assertEqual(verify_audit(db)["events"],0)
            append_audit(db,"a"*24,"create",0,1)
            db.commit()
            self.assertEqual(verify_audit(db)["events"],1)
