import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from scripts.vscode_candidate import verify_candidate

class DuplicateArchiveTests(unittest.TestCase):
    def test_duplicate_manifest_rejected_before_content_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"candidate.vsix"
            with warnings.catch_warnings():
                warnings.simplefilter("ignore",UserWarning)
                with zipfile.ZipFile(path,"w") as archive:
                    archive.writestr("extension/package.json","{}")
                    archive.writestr("extension/package.json",'{"other":true}')
            with self.assertRaisesRegex(ValueError,"Duplicate VSIX"):
                verify_candidate(path)
