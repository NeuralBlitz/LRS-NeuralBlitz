import json
import unittest
from gateway.service_identity import parse_registry, _parse_valid_size_registry

class RegistryCacheTests(unittest.TestCase):
    def test_cache_is_bounded_and_changed_configuration_is_not_stale(self):
        _parse_valid_size_registry.cache_clear()
        def registry(digest):
            return json.dumps({"a": {"token_sha256": digest, "capabilities": ["status"]}})
        first = registry("a" * 64)
        second = registry("b" * 64)
        self.assertIs(parse_registry(first), parse_registry(first))
        self.assertNotEqual(parse_registry(first), parse_registry(second))
        with self.assertRaises(ValueError):
            parse_registry("{}")
        self.assertEqual(_parse_valid_size_registry.cache_info().currsize, 1)
        with self.assertRaises(ValueError):
            parse_registry(" " * 32769)
