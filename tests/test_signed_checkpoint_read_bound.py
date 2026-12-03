import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from gateway.nbos_signed_checkpoint import _read_file, _MAX_BYTES, SignatureError

@unittest.skipUnless(hasattr(os,"getuid"),"POSIX required")
class SignatureReadBoundTests(unittest.TestCase):
    def test_growth_after_metadata_check_cannot_bypass_bound(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"key"
            path.write_bytes(b"x"*(_MAX_BYTES+1))
            original=os.fstat
            def smaller(fd):
                metadata=original(fd)
                class Metadata:
                    st_mode=metadata.st_mode
                    st_nlink=metadata.st_nlink
                    st_size=0
                return Metadata()
            with patch("gateway.nbos_signed_checkpoint.os.fstat",side_effect=smaller):
                with self.assertRaisesRegex(SignatureError,"size limit"):
                    _read_file(path,private=False)
