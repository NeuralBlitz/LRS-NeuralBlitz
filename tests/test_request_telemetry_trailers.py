import unittest
from gateway.request_telemetry import RequestTelemetry

class TrailerTests(unittest.IsolatedAsyncioTestCase):
    async def test_completion_requires_declared_trailers(self):
        telemetry = RequestTelemetry()
        async def send(message):
            pass
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "trailers": True})
            await send({"type": "http.response.body", "body": b""})
            if scope["finish"]:
                await send({"type": "http.response.trailers", "headers": []})
        for finish in (False, True):
            await telemetry.observe(app, {"type": "http", "finish": finish}, None, send)
        self.assertEqual(telemetry.snapshot()["outcomes"]["completed"], 1)
        self.assertEqual(telemetry.snapshot()["outcomes"]["incomplete"], 1)
