import unittest
from gateway.nbcl_subset import parse_program, SubsetSyntaxError

class PhysicalLineTests(unittest.TestCase):
    def test_crlf_matches_lf_and_other_separators_rejected(self):
        for separator in ("\r","\v","\f","\x1c","\x1d","\x1e","\x85","\u2028","\u2029"):
            with self.subTest(separator=repr(separator)),self.assertRaises(SubsetSyntaxError):
                parse_program("/status"+separator+"/help")
        self.assertEqual(parse_program("# comment\r\n/status\r\n/help\r\n"),
                         parse_program("# comment\n/status\n/help\n"))
