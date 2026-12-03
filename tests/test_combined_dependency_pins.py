import unittest
from gateway.check_dependency_pins import validate_combined

class CombinedPinsTests(unittest.TestCase):
    def test_normalized_names_and_cross_file_conflicts(self):
        first="--only-binary=:all:\nExample_Package==1.0\n"
        same="--only-binary=:all:\nexample-package==1.0\n"
        other="--only-binary=:all:\nexample.package==2.0\n"
        self.assertEqual(validate_combined([first,same]),1)
        with self.assertRaisesRegex(ValueError,"Conflicting dependency pins"):
            validate_combined([first,other])
