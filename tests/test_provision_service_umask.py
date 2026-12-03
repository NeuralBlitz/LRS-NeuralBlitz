import os
import stat
import tempfile
import unittest
from pathlib import Path
from gateway.provision_service import provision

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class ProvisionUmaskTests(unittest.TestCase):
    def test_restrictive_umask_still_creates_exact_private_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory).resolve()/"credential"
            old=os.umask(0o777)
            try:
                provision("monitor",["status"],str(path))
            finally:
                os.umask(old)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            self.assertEqual(len(path.read_text().strip()),64)
