import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

@unittest.skipUnless(hasattr(os,"mkfifo"),"POSIX FIFO required")
class SQLiteFifoTests(unittest.TestCase):
    def test_fifo_rejected_in_bounded_subprocess(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"db"
            os.mkfifo(path,0o600)
            child=subprocess.run([sys.executable,"-c",
                "import sys\nfrom gateway.nbos_sqlite_sessions import SQLiteSessionStore\ntry:\n SQLiteSessionStore(sys.argv[1])\nexcept ValueError:\n sys.exit(0)\nsys.exit(1)",str(path)],
                capture_output=True,timeout=3)
            self.assertEqual(child.returncode,0,child.stderr)
