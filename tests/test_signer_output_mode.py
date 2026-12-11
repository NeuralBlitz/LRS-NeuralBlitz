import os
import stat
import tempfile
import unittest
from pathlib import Path
from gateway.nbos_signed_checkpoint import _write_once, _read_file

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SignerModeTests(unittest.TestCase):
    def test_writer_and_reader_agree_under_restrictive_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"signature"
            old=os.umask(0o777)
            try:
                _write_once(path,b"test-data")
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            self.assertEqual(_read_file(path,private=True),b"test-data")
