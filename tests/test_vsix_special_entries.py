import stat
import tempfile
import unittest
import zipfile
from pathlib import Path
from scripts.vscode_candidate import verify_candidate

class SpecialEntryTests(unittest.TestCase):
    def test_symbolic_link_metadata_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"candidate.vsix"
            with zipfile.ZipFile(path,"w") as archive:
                entry=zipfile.ZipInfo("extension/syntaxes/link")
                entry.create_system=3
                entry.external_attr=(stat.S_IFLNK|0o777)<<16
                archive.writestr(entry,"../../outside")
            with self.assertRaisesRegex(ValueError,"Unsupported VSIX entry type"):
                verify_candidate(path)
