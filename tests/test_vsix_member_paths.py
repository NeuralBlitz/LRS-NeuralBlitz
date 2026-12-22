import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_vscode_candidate import CandidatePackagingTests, candidate

class UnsafeMemberPaths(CandidatePackagingTests):
    def test_path_traversal_and_nonportable_members_rejected(self):
        for member in ("extension/syntaxes/../../escape","extension/syntaxes/../bad/","extension/syntaxes/a\\b","extension/syntaxes/C:bad","extension/syntaxes//bad"):
            with self.subTest(member=member):
                with self.assertRaisesRegex(ValueError,"Unsafe VSIX member path"):
                    candidate.verify_candidate(self.create_fixture_vsix(additional=[(member,"bad")]))

