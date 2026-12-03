import os
from pathlib import Path
import tempfile
import unittest
from gateway.nbos_sqlite_checkpoint import _read_checkpoint, CheckpointError

@unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
class CheckpointParserTests(unittest.TestCase):
    def test_malformed_checkpoint_inputs_are_classified(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "db").mkdir(mode=0o700)
            (root / "trusted").mkdir(mode=0o700)
            path = root / "trusted" / "cp"
            path.touch(mode=0o600)
            for raw in (b"{", b"\xff", b"[" * 1000, b'{"a":1,"a":2}'):
                path.write_bytes(raw)
                with self.assertRaises(CheckpointError):
                    _read_checkpoint(str(path), root / "db" / "db.sqlite")
