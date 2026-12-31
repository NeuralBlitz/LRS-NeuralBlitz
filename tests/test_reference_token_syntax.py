import unittest
from starlette.requests import Request
from gateway.nbos_reference import _session_token

class SessionTokenSyntaxTests(unittest.TestCase):
    def test_generated_format_only(self):
        def extract(*values):
            return _session_token(Request({"type":"http","headers":[(b"x-nbos-session-token",v) for v in values]}))
        self.assertEqual(extract(b"a"*43),"a"*43)
        for values in ((),(b"a"*42,),(b"a"*44,),(b"!"*43,),(b"\xff"*43,),(b"a"*43,b"a"*43)):
            self.assertEqual(extract(*values),"")
