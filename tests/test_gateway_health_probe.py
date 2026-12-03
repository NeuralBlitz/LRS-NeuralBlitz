import unittest
from unittest.mock import patch, MagicMock
from gateway.health_probe import probe, MAX_RESPONSE

class HealthProbeTests(unittest.TestCase):
    def test_fixed_loopback_and_status_validation(self):
        for status, body, expected in ((200,b'{"ok":true}',True),(302,b'{}',False),
                (200,b'[]',False),(200,b"x"*(MAX_RESPONSE+1),False)):
            with patch("gateway.health_probe.http.client.HTTPConnection") as factory:
                connection = factory.return_value
                connection.getresponse.return_value = MagicMock(status=status)
                connection.getresponse.return_value.read.return_value = body
                self.assertEqual(probe(8765,"reference","a"*43),expected)
                factory.assert_called_once_with("127.0.0.1",8765,timeout=3.0)
                connection.request.assert_called_once_with("GET","/status",headers={"Authorization":"Bearer "+"a"*43})
                connection.close.assert_called_once()
    def test_invalid_credential_or_target_never_connects(self):
        with patch("gateway.health_probe.http.client.HTTPConnection") as factory:
            for port,target,token in ((0,"reference","a"*43),(8765,"unknown","a"*43),
                                      (8765,"reference","a"*43+"\n")):
                with self.assertRaises(ValueError):
                    probe(port,target,token)
            factory.assert_not_called()
