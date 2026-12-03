import tempfile
import unittest
from pathlib import Path
from gateway.preflight import check
from gateway.nbos_startup_integrity import SQLITE_PATH

class PreflightStoragePathTests(unittest.TestCase):
    def test_invalid_explicit_path_and_no_creation(self):
        env={"LRS_GATEWAY_API_TOKEN":"a"*43}
        for path in ("","relative.db"):
            with self.assertRaises(ValueError):
                check({**env,SQLITE_PATH:path})
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"state.db"
            self.assertEqual(check({**env,SQLITE_PATH:str(path)})["auth_mode"],"legacy")
            self.assertFalse(path.exists())
