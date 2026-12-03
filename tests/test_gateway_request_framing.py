"""Direct ASGI regression coverage of authenticated HTTP body framing."""
import asyncio
import os
import unittest
from unittest.mock import patch

from gateway.security import GatewayAuthMiddleware

TOKEN = "test-only-gateway-framing-token-0123456789"


class GatewayFramingTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, messages, lengths=(), *, delay=0, auth=True):
        seen, sent = [], []
        async def downstream(scope, receive, send):
            seen.append(await receive())
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"ok"})
        iterator = iter(messages)
        async def receive():
            if delay:
                await asyncio.sleep(delay)
            return next(iterator)
        async def send(message):
            sent.append(message)
        headers = [(b"content-length", length) for length in lengths]
        if auth:
            headers.append((b"authorization", ("Bearer " + TOKEN).encode()))
        scope = {"type": "http", "path": "/test", "method": "POST", "headers": headers}
        with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": TOKEN}):
            await GatewayAuthMiddleware(downstream)(scope, receive, send)
        return sent[0]["status"] if sent else None, seen

    @staticmethod
    def chunk(data=b"", more=False):
        return {"type": "http.request", "body": data, "more_body": more}

    async def test_decimal_length_rejects_non_http_integer_forms(self):
        for value in (b"+3", b"-0", b" 3", b"3 ", b"1_0", b"", b"0" * 21):
            with self.subTest(value=value):
                self.assertEqual(await self.request([], [value]), (400, []))

    async def test_duplicate_and_mismatched_lengths_rejected(self):
        self.assertEqual(await self.request([], [b"3", b"3"]), (400, []))
        self.assertEqual(await self.request([self.chunk(b"ab")], [b"3"]), (400, []))
        self.assertEqual(await self.request([self.chunk(b"abcd")], [b"3"]), (400, []))

    async def test_chunked_and_declared_bodies_replayed_exactly(self):
        for lengths in ([], [b"4"]):
            code, seen = await self.request(
                [self.chunk(b"ab", True), self.chunk(b"" , True), self.chunk(b"cd")],
                lengths,
            )
            self.assertEqual(code, 200)
            self.assertEqual(seen, [self.chunk(b"abcd")])

    async def test_slow_body_times_out_without_dispatch(self):
        with patch("gateway.security.MAX_GATEWAY_BODY_SECONDS", 0.01):
            self.assertEqual(await self.request([self.chunk()], delay=0.1), (408, []))

    async def test_size_limit_and_authentication_precede_dispatch(self):
        with patch("gateway.security.MAX_GATEWAY_BODY_BYTES", 3):
            self.assertEqual(await self.request([], [b"4"]), (413, []))
            self.assertEqual(await self.request([self.chunk(b"abcd")]), (413, []))
        self.assertEqual(await self.request([], auth=False), (401, []))

    async def test_disconnect_and_unexpected_message(self):
        self.assertEqual(await self.request([{"type": "http.disconnect"}]), (None, []))
        self.assertEqual(await self.request([{"type": "unexpected"}]), (400, []))

    async def test_error_response_backpressure_does_not_start_second_response(self):
        starts = []
        async def receive():
            return {"type": "unexpected"}
        async def send(message):
            if message["type"] == "http.response.start":
                starts.append(message["status"])
            elif len(starts) == 1:
                await asyncio.sleep(0.05)
        async def downstream(*args):
            self.fail("Rejected request reached downstream")
        scope = {"type": "http", "path": "/test", "method": "POST",
                 "headers": [(b"authorization", ("Bearer " + TOKEN).encode())]}
        with patch.dict(os.environ, {"LRS_GATEWAY_API_TOKEN": TOKEN}):
            with patch("gateway.security.MAX_GATEWAY_BODY_SECONDS", 0.01):
                await GatewayAuthMiddleware(downstream)(scope, receive, send)
        self.assertEqual(starts, [400])
