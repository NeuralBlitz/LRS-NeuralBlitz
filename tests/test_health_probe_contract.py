import unittest
from unittest.mock import MagicMock,patch
from gateway.health_probe import probe

class HealthProbeContractTests(unittest.TestCase):
    def test_reference_response_requires_boolean_success(self):
        for raw,expected in ((b'{"ok":true}',True),(b'{"ok":false}',False),(b'{"ok":1}',False),(b'{"other":true}',False)):
            with patch("gateway.health_probe.http.client.HTTPConnection") as factory:
                factory.return_value.getresponse.return_value=MagicMock(status=200)
                factory.return_value.getresponse.return_value.read.return_value=raw
                self.assertEqual(probe(8765,"reference","a"*43),expected)
    def test_invalid_timeout_never_connects(self):
        with patch("gateway.health_probe.http.client.HTTPConnection") as factory:
            for timeout in (0,-1,31,float("nan"),float("inf"),True):
                with self.assertRaises(ValueError):
                    probe(8765,"reference","a"*43,timeout=timeout)
            factory.assert_not_called()
