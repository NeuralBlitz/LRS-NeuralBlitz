import os
import stat
import tempfile
import unittest
from pathlib import Path
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class BackupModeTests(unittest.TestCase):
    def test_restrictive_umask_does_not_break_backup_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"source").mkdir(mode=0o700)
            (root/"backup").mkdir(mode=0o700)
            src=root/"source"/"db"
            dst=root/"backup"/"db"
            SQLiteSessionStore(str(src))
            old=os.umask(0o777)
            try:
                backup(str(src),str(dst))
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(dst.stat().st_mode),0o600)
