import unittest
from gateway.check_dependency_pins import validate, ROOT, FILES

class DependencyPinPolicyTests(unittest.TestCase):
    def test_tracked_requirement_files(self):
        for path in FILES:
            self.assertGreater(validate((ROOT/path).read_text()),0)
    def test_reject_ambiguous_or_unpinned_requirements(self):
        for text in ("foo==1.0", "--only-binary=:all:\nfoo>=1.0",
                     "--only-binary=:all:\nfoo==1.0\nFoo==2.0",
                     "--only-binary=:all:\nfoo @ https://example.com/foo",
                     "--only-binary=:all:\nfoo==1.*"):
            with self.assertRaises(ValueError):
                validate(text)
