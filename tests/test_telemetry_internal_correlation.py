import unittest
from gateway.request_telemetry import RequestTelemetry

class InternalCorrelationTests(unittest.IsolatedAsyncioTestCase):
    async def test_internal_id_matches_response_and_does_not_mutate_input(self):
        scope={"type":"http","lrs.request_id":"spoof"}
        seen=[]
        async def app(s,receive,send):
            seen.append(s["lrs.request_id"])
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b""})
        async def send(m):
            if m["type"]=="http.response.start":
                self.assertEqual(dict(m["headers"])[b"x-request-id"],seen[0].encode())
        await RequestTelemetry().observe(app,scope,None,send)
        self.assertRegex(seen[0],r"^[a-f0-9]{32}$")
        self.assertEqual(scope["lrs.request_id"],"spoof")
