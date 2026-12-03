import unittest
from unittest.mock import MagicMock,patch
from gateway.health_probe import probe

class AmbiguousProbeTests(unittest.TestCase):
    def test_duplicate_or_nonfinite_status_rejected(self):
        for body in (b'{"ok":false,"ok":true}',b'{"ok":true,"value":NaN}'):
            with patch("gateway.health_probe.http.client.HTTPConnection") as factory:
                response=MagicMock(status=200)
                response.read.return_value=body
                factory.return_value.getresponse.return_value=response
                with self.assertRaises(ValueError):
                    probe(8765,"reference","a"*43)
                factory.return_value.close.assert_called_once()
