import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class BackupDeadlineTests(unittest.TestCase):
    def test_copy_deadline_cleans_up_failed_destination(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for name in ("source","backup"):
                (root/name).mkdir(mode=0o700)
            src=root/"source"/"db"
            dst=root/"backup"/"db"
            SQLiteSessionStore(str(src))
            with patch("gateway.nbos_backup.time.monotonic",side_effect=[0,31]):
                with self.assertRaises(TimeoutError):
                    backup(str(src),str(dst))
            self.assertFalse(dst.exists())
            self.assertTrue(src.exists())
