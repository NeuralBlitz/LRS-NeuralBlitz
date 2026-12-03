import os
import tempfile
import unittest
from pathlib import Path
from gateway.nbos_backup import backup
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class BackupSidecarTests(unittest.TestCase):
    def test_existing_sidecar_is_preserved_and_backup_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            (root/"state").mkdir(mode=0o700)
            (root/"backup").mkdir(mode=0o700)
            source=root/"state"/"db"
            dest=root/"backup"/"db"
            SQLiteSessionStore(str(source))
            for suffix in ("-wal","-shm","-journal"):
                side=Path(str(dest)+suffix)
                side.write_bytes(b"existing")
                with self.assertRaisesRegex(ValueError,"sidecar"):
                    backup(str(source),str(dest))
                self.assertFalse(dest.exists())
                self.assertEqual(side.read_bytes(),b"existing")
                side.unlink()
