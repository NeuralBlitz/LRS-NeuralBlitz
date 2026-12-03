"""ASGI telemetry regression without external services."""
import asyncio
import json
import unittest
from unittest.mock import patch

from gateway.request_telemetry import RequestTelemetry


class TelemetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_correlation_and_bounded_log_fields(self):
        telemetry = RequestTelemetry(log_requests=True)
        sent = []
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"X-Request-ID", b"spoof"), (b"x-request-id", b"other")]})
            await send({"type": "http.response.body", "body": b"secret"})
        async def send(message):
            sent.append(message)
        with self.assertLogs("gateway.requests", level="INFO") as logs:
            for _ in range(2):
                await telemetry.observe(app, {"type": "http", "path": "/secret",
                    "headers": [(b"authorization", b"secret")]}, None, send)
        ids = [m["headers"] for m in sent if m["type"] == "http.response.start"]
        self.assertEqual([len(h) for h in ids], [1, 1])
        self.assertNotEqual(ids[0], ids[1])
        for header, record in zip(ids, logs.records):
            data = json.loads(record.getMessage())
            self.assertEqual(set(data), {"event", "request_id", "status_class", "outcome", "duration_ns"})
            self.assertEqual(header, [(b"x-request-id", data["request_id"].encode())])
            self.assertRegex(data["request_id"], r"^[0-9a-f]{32}$")
            self.assertNotIn("secret", record.getMessage())
        snapshot = telemetry.snapshot()
        self.assertEqual(snapshot["active"], 0)
        self.assertEqual(snapshot["status_classes"]["4xx"], 2)
        self.assertEqual(snapshot["outcomes"]["completed"], 2)
        self.assertGreaterEqual(snapshot["duration_ns_total"], 0)

    async def test_cancel_and_incomplete_outcomes(self):
        telemetry = RequestTelemetry()
        entered = asyncio.Event()
        async def wait_app(*args):
            entered.set()
            await asyncio.Future()
        task = asyncio.create_task(telemetry.observe(wait_app, {"type": "http"}, None, None))
        await entered.wait()
        self.assertEqual(telemetry.snapshot()["active"], 1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        async def incomplete(*args):
            return None
        await telemetry.observe(incomplete, {"type": "http"}, None, None)
        snapshot = telemetry.snapshot()
        self.assertEqual(snapshot["active"], 0)
        self.assertEqual(snapshot["outcomes"]["cancelled"], 1)
        self.assertEqual(snapshot["outcomes"]["incomplete"], 1)
        self.assertEqual(snapshot["status_classes"]["unknown"], 2)

    async def test_send_failure_and_log_failure_do_not_mask_error(self):
        telemetry = RequestTelemetry(log_requests=True)
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200})
        async def send(message):
            raise RuntimeError("transport failed")
        with patch("gateway.request_telemetry._LOG.info", side_effect=ValueError("sink failed")):
            with self.assertRaisesRegex(RuntimeError, "transport failed"):
                await telemetry.observe(app, {"type": "http"}, None, send)
        self.assertEqual(telemetry.snapshot()["outcomes"]["error"], 1)
        self.assertEqual(telemetry.snapshot()["status_classes"]["unknown"], 1)
        self.assertEqual(telemetry.snapshot()["active"], 0)

    async def test_non_http_bypasses_and_snapshots_are_detached(self):
        telemetry = RequestTelemetry()
        async def app(scope, receive, send):
            return "bypassed"
        self.assertEqual(await telemetry.observe(app, {"type": "websocket"}, None, None), "bypassed")
        snapshot = telemetry.snapshot()
        snapshot["outcomes"]["error"] = 99
        self.assertEqual(sum(telemetry.snapshot()["outcomes"].values()), 0)
