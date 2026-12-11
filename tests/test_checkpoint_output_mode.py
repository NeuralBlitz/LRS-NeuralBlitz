import os
import sqlite3
import stat
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from gateway.nbos_sqlite_audit import init_audit, append_audit
from gateway.nbos_sqlite_checkpoint import create_checkpoint, verify_checkpoint

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class CheckpointModeTests(unittest.TestCase):
    def test_checkpoint_under_restrictive_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"state").mkdir(mode=0o700)
            (root/"trust").mkdir(mode=0o700)
            db=root/"state"/"db"
            cp=root/"trust"/"cp"
            with closing(sqlite3.connect(db)) as conn:
                conn.execute("CREATE TABLE reference_sessions(session_id TEXT,version INTEGER)")
                init_audit(conn)
                conn.execute("BEGIN IMMEDIATE")
                append_audit(conn,"a"*24,"create",0,1)
                conn.commit()
            old=os.umask(0o777)
            try:
                create_checkpoint(str(db),str(cp))
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(cp.stat().st_mode),0o600)
            self.assertTrue(verify_checkpoint(str(db),str(cp))["ok"])
