import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from scripts.vscode_candidate import verify_candidate

class ExpansionBudgetTests(unittest.TestCase):
    def test_member_limit_applies_before_crc_read(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"candidate.vsix"
            with zipfile.ZipFile(path,"w") as archive:
                for i in range(201):
                    archive.writestr("extension/syntaxes/test"+str(i),"")
            with patch.object(zipfile.ZipFile,"testzip",side_effect=AssertionError("unexpected CRC read")):
                with self.assertRaisesRegex(ValueError,"expanded size budget"):
                    verify_candidate(path)
