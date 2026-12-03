import unittest
from gateway.service_identity import ROUTES,required_capability

class ImmutableRouteMapTests(unittest.TestCase):
    def test_policy_cannot_be_modified(self):
        with self.assertRaises(TypeError):
            ROUTES[("GET","/private")]="status"
        with self.assertRaises(TypeError):
            del ROUTES[("GET","/status")]
        self.assertIsNone(required_capability("GET","/private"))
        self.assertEqual(required_capability("GET","/status"),"status")
