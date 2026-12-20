"""Shared development-only bearer boundary for gateway and reference adapter.

Local bearer or opt-in scoped service credentials; no OAuth, rate limit,
TLS termination, per-user access control or public ingress security is implied.
Authenticated HTTP requests are bounded to 1 MiB.
"""

import asyncio
import hmac
import os
from fastapi.responses import JSONResponse
from gateway.request_admission import RequestAdmission
from gateway.request_telemetry import RequestTelemetry
from gateway.service_identity import (
    REGISTRY_ENV, PRINCIPAL_SCOPE_KEY, parse_registry, authenticate_service, permits,
)

# Bound authenticated HTTP request bodies before FastAPI decodes JSON or loads
# optional experimental handlers. This is a local resource limit, not a rate
# limiter, reverse proxy, or production DoS defense.
MAX_GATEWAY_BODY_BYTES = 1024 * 1024
MAX_GATEWAY_BODY_SECONDS = 10.0


class GatewayAuthMiddleware:
    """Fail-closed local bearer or scoped service credential boundary.

    Only the static public homepage (GET /) is unauthenticated. This protects
    both declared HTTP routes and any optional, dynamically added endpoints.
    The token must be provisioned outside the repository. This is not OAuth,
    user RBAC, session ownership, or evidence of production-ready security.
    """

    def __init__(self, app):
        self.app = app
        self._admission = RequestAdmission()
        self._telemetry = RequestTelemetry(
            log_requests=os.environ.get("LRS_GATEWAY_REQUEST_LOGGING") == "1"
        )

    async def __call__(self, scope, receive, send):
        return await self._telemetry.observe(self._handle, scope, receive, send)

    async def _handle(self, scope, receive, send):
        scope_type = scope.get("type")
        if scope_type not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        if PRINCIPAL_SCOPE_KEY in scope:
            scope = dict(scope)
            scope.pop(PRINCIPAL_SCOPE_KEY)
        if (
            scope_type == "http"
            and scope.get("path") == "/"
            and not scope.get("root_path")
            and scope.get("method") == "GET"
        ):
            return await self.app(scope, receive, send)

        supplied = [
            value for name, value in scope.get("headers", [])
            if name.lower() == b"authorization"
        ]
        # Scoped mode never falls back to the development bearer token.
        required = os.environ.get("LRS_GATEWAY_SCOPED_AUTH_REQUIRED", "0")
        scoped_mode = REGISTRY_ENV in os.environ or required == "1"
        principal = None
        if required not in ("0", "1"):
            configured = authorized = False
        elif scoped_mode:
            try:
                records = parse_registry(os.environ[REGISTRY_ENV])
                configured = True
            except (ValueError, RecursionError, KeyError):
                configured = False
            if configured:
                principal = authenticate_service(records, supplied)
            authorized = principal is not None
        else:
            token = os.environ.get("LRS_GATEWAY_API_TOKEN", "")
            configured = (
                32 <= len(token) <= 512
                and token.isascii()
                and all(33 <= ord(c) <= 126 for c in token)
            )
            authorized = configured and len(supplied) == 1 and hmac.compare_digest(
                supplied[0], b"Bearer " + token.encode("ascii")
            )
        if not configured:
            if scope_type == "websocket":
                await send({"type": "websocket.close", "code": 1013})
            else:
                response = JSONResponse(
                    {"detail": "Gateway authentication is not configured"},
                    status_code=503,
                    headers={"Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
            return

        if not authorized:
            if scope_type == "websocket":
                await send({"type": "websocket.close", "code": 4401})
            else:
                response = JSONResponse(
                    {"detail": "Bearer token required"},
                    status_code=401,
                    headers={
                        "WWW-Authenticate": "Bearer",
                        "Cache-Control": "no-store",
                    },
                )
                await response(scope, receive, send)
            return
        if scoped_mode:
            # Scope policy is for the exact root-mounted HTTP routes only.
            # Unknown routes, mounts and WebSockets are denied by default.
            if (scope_type != "http" or scope.get("root_path")
                    or not permits(principal, scope.get("method", ""), scope.get("path", ""))):
                if scope_type == "websocket":
                    await send({"type": "websocket.close", "code": 4403})
                else:
                    response = JSONResponse(
                        {"detail": "Service capability required"},
                        status_code=403, headers={"Cache-Control": "no-store"},
                    )
                    await response(scope, receive, send)
                return
            scope = dict(scope)
            scope[PRINCIPAL_SCOPE_KEY] = principal
        if scope_type == "http":
            owner = principal.service_id if principal is not None else None
            with self._admission.admit(owner) as admitted:
                if not admitted:
                    draining = self._admission.snapshot()["draining"]
                    response = JSONResponse(
                        {"detail": "Gateway draining" if draining else "Gateway request capacity exceeded"},
                        status_code=503 if draining else 429,
                        headers={"Cache-Control": "no-store", "Retry-After": "1"},
                    )
                    await response(scope, receive, send)
                    return
                async def private_send(message):
                    if message.get("type") == "http.response.start":
                        headers = [(key, value) for key, value in message.get("headers", [])
                                   if key.lower() != b"cache-control"]
                        headers.append((b"cache-control", b"no-store"))
                        message = {**message, "headers": headers}
                    await send(message)
                return await self._serve_http(scope, receive, private_send)
        return await self.app(scope, receive, send)

    async def _serve_http(self, scope, receive, send):
        # Authenticate first so unauthenticated traffic cannot force body
        # buffering. Enforce both declared size and streamed bytes; chunked
        # requests must not bypass the limit.
        lengths = [
            value for name, value in scope.get("headers", [])
            if name.lower() == b"content-length"
        ]
        transfers = [value for name, value in scope.get("headers", [])
                     if name.lower() == b"transfer-encoding"]
        if lengths and transfers:
            response = JSONResponse(
                {"detail": "Ambiguous HTTP request framing"}, status_code=400,
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        if len(lengths) > 1:
            response = JSONResponse(
                {"detail": "Invalid Content-Length headers"},
                status_code=400, headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        declared = None
        if lengths:
            try:
                # RFC decimal digits only; reject signs, whitespace and
                # Python-specific integer syntax before conversion.
                raw = lengths[0]
                if not raw.isdigit() or len(raw) > 20:
                    raise ValueError("invalid decimal length")
                declared = int(raw)
            except (UnicodeDecodeError, ValueError):
                response = JSONResponse(
                    {"detail": "Invalid Content-Length"},
                    status_code=400, headers={"Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return
            if declared > MAX_GATEWAY_BODY_BYTES:
                response = JSONResponse(
                    {"detail": "Gateway request body limit exceeded"},
                    status_code=413, headers={"Cache-Control": "no-store"},
                )
                await response(scope, receive, send)
                return

        # A bytearray avoids retaining a Python object for each chunk.
        # A total deadline bounds slow or empty-chunk request streams.
        buffered = bytearray()
        rejection = None
        try:
            async with asyncio.timeout(MAX_GATEWAY_BODY_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    if message["type"] != "http.request":
                        rejection = (400, "Invalid HTTP request framing")
                        break
                    chunk = message.get("body", b"")
                    if type(chunk) is not bytes or type(message.get("more_body", False)) is not bool:
                        rejection = (400, "Invalid HTTP request framing")
                        break
                    size = len(buffered) + len(chunk)
                    if size > MAX_GATEWAY_BODY_BYTES:
                        rejection = (413, "Gateway request body limit exceeded")
                        break
                    if declared is not None and size > declared:
                        rejection = (400, "Content-Length mismatch")
                        break
                    buffered.extend(chunk)
                    if not message.get("more_body", False):
                        break
                    # Yield even if the ASGI receive coroutine has no
                    # suspension point, so the deadline can be observed.
                    await asyncio.sleep(0)
        except TimeoutError:
            rejection = (408, "Gateway request body timeout")
        # Response transmission must be outside the read deadline. Once
        # response.start has been sent, a timeout must not start a second
        # response while the transport is applying backpressure.
        if rejection is not None:
            code, detail = rejection
            response = JSONResponse(
                {"detail": detail}, status_code=code,
                headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return
        if declared is not None and len(buffered) != declared:
            response = JSONResponse(
                {"detail": "Content-Length mismatch"},
                status_code=400, headers={"Cache-Control": "no-store"},
            )
            await response(scope, receive, send)
            return

        # Replay the bounded body exactly once to the existing ASGI app;
        # later receive calls retain disconnect semantics.
        body = bytes(buffered)
        del buffered
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay_receive, send)
