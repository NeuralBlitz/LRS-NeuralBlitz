import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts import vscode_candidate

@unittest.skipUnless(hasattr(os,"symlink"),"symlink support required")
class StageSymlinkTests(unittest.TestCase):
    def test_asset_tree_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)/"source"
            root.mkdir()
            (root/"syntaxes").mkdir()
            outside=Path(directory)/"outside"
            outside.write_text("private")
            (root/"syntaxes"/"link").symlink_to(outside)
            with patch.object(vscode_candidate,"ROOT",root):
                with self.assertRaisesRegex(ValueError,"Symbolic link"):
                    vscode_candidate.stage_extension(Path(directory)/"stage")
