"""Bounded, privacy-preserving HTTP request correlation and telemetry."""
import asyncio
import json
import logging
from threading import Lock
import time
from uuid import uuid4

_LOG = logging.getLogger("gateway.requests")
_STATUS_CLASSES = ("1xx", "2xx", "3xx", "4xx", "5xx", "unknown")
_OUTCOMES = ("completed", "incomplete", "cancelled", "error")
_LATENCY_MS = (1, 5, 10, 50, 100, 500, 1000, 5000, 10000)


class RequestTelemetry:
    """Fixed-cardinality per-instance counters, no request content retained."""

    def __init__(self, *, log_requests=False):
        self._lock = Lock()
        self._log_requests = log_requests
        self._active = 0
        self._status = dict.fromkeys(_STATUS_CLASSES, 0)
        self._outcomes = dict.fromkeys(_OUTCOMES, 0)
        self._duration_ns = 0
        self._latency = dict.fromkeys((*_LATENCY_MS, "inf"), 0)

    def snapshot(self):
        with self._lock:
            return {"active": self._active, "status_classes": dict(self._status),
                    "outcomes": dict(self._outcomes), "duration_ns_total": self._duration_ns,
                    "latency_le_ms": dict(self._latency)}

    async def observe(self, app, scope, receive, send):
        if scope.get("type") != "http":
            return await app(scope, receive, send)
        request_id = uuid4().hex
        scope = dict(scope)
        scope["lrs.request_id"] = request_id
        started = time.monotonic_ns()
        status = None
        complete = False
        expects_trailers = False
        body_finished = False
        outcome = "incomplete"
        with self._lock:
            self._active += 1

        async def correlated_send(message):
            nonlocal status, complete, expects_trailers, body_finished
            kind = message.get("type")
            if kind == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", [])
                           if k.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                await send({**message, "headers": headers})
                status = message.get("status")
                expects_trailers = message.get("trailers", False)
            else:
                await send(message)
                if kind == "http.response.body" and not message.get("more_body", False):
                    body_finished = status is not None
                    complete = body_finished and not expects_trailers
                elif kind == "http.response.trailers" and not message.get("more_trailers", False):
                    complete = body_finished and expects_trailers

        try:
            result = await app(scope, receive, correlated_send)
            outcome = "completed" if complete else "incomplete"
            return result
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        except BaseException:
            outcome = "error"
            raise
        finally:
            elapsed = max(0, time.monotonic_ns() - started)
            category = (f"{status // 100}xx" if type(status) is int and 100 <= status <= 599
                        else "unknown")
            with self._lock:
                self._active -= 1
                self._status[category] += 1
                self._outcomes[outcome] += 1
                self._duration_ns += elapsed
                for bound in _LATENCY_MS:
                    if elapsed <= bound * 1_000_000:
                        self._latency[bound] += 1
                self._latency["inf"] += 1
            if self._log_requests:
                # Fixed fields only. No paths, identities, headers, body or exception text.
                try:
                    _LOG.info(json.dumps({"event": "http_request", "request_id": request_id,
                                         "status_class": category, "outcome": outcome,
                                         "duration_ns": elapsed}, separators=(",", ":")))
                except Exception:
                    # A failing log sink must not mask the application outcome.
                    pass
