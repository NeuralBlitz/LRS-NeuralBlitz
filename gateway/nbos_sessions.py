"""Bounded in-memory NBCL reference sessions; never a production identity service.

A shared development bearer authorizes access to the HTTP reference service.
Each session additionally requires its independently generated secret on
every operation. Sessions are process-local, fixed-lifetime, versioned,
serially committed and never backed by disk, shell or an external agent.
"""

import asyncio
from dataclasses import dataclass, field
import hashlib
import hmac
import math
import re
import secrets
import time
from typing import Callable

from gateway.nbcl_subset import SubsetSyntaxError, run_program

MIN_TTL_SECONDS = 30
MAX_TTL_SECONDS = 900
MAX_ACTIVE_SESSIONS = 32
MAX_ACTIVE_SESSIONS_PER_OWNER = 8
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{24}", re.ASCII)


class SessionFault(Exception):
    """A non-sensitive, fixed-code HTTP failure."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


@dataclass
class _Session:
    secret_digest: bytes
    deadline: float
    owner: str | None = None
    version: int = 0
    registers: dict[str, int] = field(default_factory=dict)


class SessionStore:
    """Serialized per-process reference store; limits and expiry are enforced.

    One asyncio.Lock deliberately serializes create/read/execute/revoke
    operations. A parsed program is at most 16 pure, bounded instructions;
    a single-process lock keeps optimistic version checking and commits
    atomic even for concurrent requests. This is not a distributed lock.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = asyncio.Lock()
        self._sessions: dict[str, _Session] = {}

    def _prune(self, now: float) -> None:
        if type(now) not in (int, float) or not math.isfinite(now):
            raise RuntimeError("Invalid reference session clock")
        for key, entry in list(self._sessions.items()):
            if now >= entry.deadline:
                del self._sessions[key]

    def _authorized(self, identifier: str, secret: str, owner: str | None = None) -> _Session:
        if (
            not isinstance(identifier, str)
            or _SESSION_ID.fullmatch(identifier) is None
            or not isinstance(secret, str)
            or len(secret) != 43
            or not secret.isascii()
        ):
            raise SessionFault(404, "session_unavailable")
        entry = self._sessions.get(identifier)
        if entry is None:
            raise SessionFault(404, "session_unavailable")
        digest = hashlib.sha256(secret.encode("ascii")).digest()
        if not hmac.compare_digest(digest, entry.secret_digest) or entry.owner != owner:
            raise SessionFault(404, "session_unavailable")
        return entry

    async def create(self, ttl_seconds: int = MAX_TTL_SECONDS, *, owner: str | None = None) -> dict:
        if type(ttl_seconds) is not int or not (
            MIN_TTL_SECONDS <= ttl_seconds <= MAX_TTL_SECONDS
        ):
            raise SessionFault(422, "invalid_session_ttl")
        async with self._lock:
            now = self._clock()
            self._prune(now)
            if len(self._sessions) >= MAX_ACTIVE_SESSIONS:
                raise SessionFault(429, "session_capacity_exceeded")
            if owner is not None and sum(
                entry.owner == owner for entry in self._sessions.values()
            ) >= MAX_ACTIVE_SESSIONS_PER_OWNER:
                raise SessionFault(429, "session_owner_capacity_exceeded")
            identifier = secrets.token_urlsafe(18)  # 144 bits; 24 URL-safe chars
            if identifier in self._sessions:
                raise SessionFault(503, "session_identifier_collision")
            secret = secrets.token_urlsafe(32)      # 256 bits; 43 chars
            self._sessions[identifier] = _Session(
                secret_digest=hashlib.sha256(secret.encode("ascii")).digest(),
                deadline=now + ttl_seconds,
                owner=owner,
            )
            # Only the creating response carries the plaintext secret.
            return {
                "session_id": identifier,
                "session_token": secret,
                "version": 0,
                "expires_in_seconds": ttl_seconds,
                "max_active_sessions": MAX_ACTIVE_SESSIONS,
            }

    @staticmethod
    def _register_snapshot(entry: _Session) -> dict[str, int]:
        return dict(sorted(entry.registers.items()))

    async def inspect(self, identifier: str, secret: str, *, owner: str | None = None) -> dict:
        async with self._lock:
            now = self._clock()
            self._prune(now)
            entry = self._authorized(identifier, secret, owner)
            return {
                "session_id": identifier,
                "version": entry.version,
                "registers": self._register_snapshot(entry),
                "expires_in_seconds": math.ceil(entry.deadline - now),
            }

    async def execute(
        self, identifier: str, secret: str, source: str, expected_version: int,
        status_provider: Callable[[], dict], *, owner: str | None = None,
    ) -> dict:
        async with self._lock:
            self._prune(self._clock())
            entry = self._authorized(identifier, secret, owner)
            if type(expected_version) is not int or expected_version < 0:
                raise SessionFault(422, "invalid_expected_version")
            if expected_version != entry.version:
                raise SessionFault(409, "session_version_conflict")
            # Work on an isolated snapshot. Source parsing, local transition
            # preflight and all arithmetic finish before a single commit.
            # SubsetSyntaxError is returned as a generic 422 by the HTTP layer.
            outcome = run_program(
                source, status_provider, initial_locals=self._register_snapshot(entry)
            )
            entry.registers = dict(outcome["final_locals"])
            entry.version += 1
            return {
                **outcome,
                "session_id": identifier,
                "version": entry.version,
            }

    async def revoke(self, identifier: str, secret: str, *, owner: str | None = None) -> None:
        async with self._lock:
            self._prune(self._clock())
            self._authorized(identifier, secret, owner)
            del self._sessions[identifier]
