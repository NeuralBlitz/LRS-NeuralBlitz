import unittest
from unittest.mock import patch
from gateway.request_telemetry import RequestTelemetry

class LatencyBucketTests(unittest.IsolatedAsyncioTestCase):
    async def test_cumulative_buckets_and_detached_snapshot(self):
        telemetry=RequestTelemetry()
        async def app(*args):
            return None
        with patch("gateway.request_telemetry.time.monotonic_ns",side_effect=[0,6_000_000]):
            await telemetry.observe(app,{"type":"http"},None,None)
        snapshot=telemetry.snapshot()["latency_le_ms"]
        self.assertEqual(snapshot[5],0)
        self.assertEqual(snapshot[10],1)
        self.assertEqual(snapshot["inf"],1)
        snapshot[10]=0
        self.assertEqual(telemetry.snapshot()["latency_le_ms"][10],1)
