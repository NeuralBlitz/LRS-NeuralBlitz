import hashlib
import os
from pathlib import Path
import stat
import tempfile
import unittest
from gateway.provision_service import provision
from gateway.service_identity import authenticate_service, parse_registry
import json

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class ProvisionTests(unittest.TestCase):
    def test_token_custody_digest_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"token"
            record=provision("monitor",["status"],str(path))
            token=path.read_text().strip()
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            self.assertEqual(record["monitor"]["token_sha256"],hashlib.sha256(token.encode()).hexdigest())
            self.assertEqual(authenticate_service(parse_registry(json.dumps(record)),[("Bearer "+token).encode()]).service_id,"monitor")
            with self.assertRaises(FileExistsError):
                provision("monitor",["status"],str(path))
            self.assertEqual(path.read_text().strip(),token)
