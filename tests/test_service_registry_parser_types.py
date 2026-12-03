import unittest
from gateway.service_identity import parse_registry

class RegistryParserTypeTests(unittest.TestCase):
    def test_invalid_types_and_deep_nesting(self):
        for raw in (None,{},[],b"{}",1,"["*2000,"{"):
            with self.subTest(raw_type=type(raw).__name__),self.assertRaises(ValueError):
                parse_registry(raw)
