import unittest
from gateway.nbos_reference import reference_capabilities
from gateway.nbos_sessions import MIN_TTL_SECONDS,MAX_TTL_SECONDS,MAX_ACTIVE_SESSIONS,MAX_ACTIVE_SESSIONS_PER_OWNER

class CapabilityLimitTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_matches_store_limits(self):
        info=(await reference_capabilities())["reference_sessions"]
        self.assertEqual(info["ttl_seconds_min"],MIN_TTL_SECONDS)
        self.assertEqual(info["ttl_seconds_max"],MAX_TTL_SECONDS)
        self.assertEqual(info["max_active"],MAX_ACTIVE_SESSIONS)
        self.assertEqual(info["max_active_per_scoped_service"],MAX_ACTIVE_SESSIONS_PER_OWNER)
