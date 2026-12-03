import unittest
from unittest.mock import patch
from gateway.preflight import check

class PreflightTests(unittest.TestCase):
    def test_auth_and_integrity_checks(self):
        self.assertEqual(check({"LRS_GATEWAY_API_TOKEN":"a"*43}),
                         {"auth_mode":"legacy","startup_checkpoint_verified":False})
        for env in ({},{"LRS_GATEWAY_API_TOKEN":"a"*43,"LRS_GATEWAY_SCOPED_AUTH_REQUIRED":"1"},
                    {"LRS_GATEWAY_API_TOKEN":"a"*43,"LRS_GATEWAY_SERVICE_IDENTITIES":""},
                    {"LRS_GATEWAY_API_TOKEN":"a"*43+"\x00"}):
            with self.assertRaises(ValueError):
                check(env)
        with patch("gateway.preflight.verify_startup_integrity",return_value=True):
            self.assertTrue(check({"LRS_GATEWAY_API_TOKEN":"a"*43})["startup_checkpoint_verified"])
