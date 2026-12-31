"""Opt-in SQLite persistence for strictly bounded NBCL reference sessions.

Single-host, same-UID development storage. SQLite BEGIN IMMEDIATE serializes
writers across independent connections and processes; synchronous=FULL and
WAL provide transaction recovery, not a claim of production high availability.
No arbitrary NBCL execution, file access FROM instructions, or user identity.
"""

from contextlib import closing
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time
from typing import Callable
from urllib.parse import quote

from gateway.nbcl_subset import MAX_ABS_OPERAND, MAX_LOCAL_REGISTERS, SubsetSyntaxError, run_program
from gateway.storage_workers import SQLITE_WORKERS, StorageBusy
from gateway.nbos_sessions import (
    MAX_ACTIVE_SESSIONS, MAX_ACTIVE_SESSIONS_PER_OWNER,
    MAX_TTL_SECONDS, MIN_TTL_SECONDS, SessionFault,
)
from gateway.nbos_sqlite_audit import (
    AuditCapacityError, AuditIntegrityError, append_audit, init_audit,
)

_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{24}", re.ASCII)


class SQLiteSessionStore:
    """Fixed-capacity SQL store with independently authenticated versioned CAS.

    An explicitly configured, owned, private directory is required; the DB
    and WAL sidecars may contain session register values and secret digests.
    A connection and BEGIN IMMEDIATE transaction are created per operation
    so locks coordinate *across processes*. SQLite work runs in a thread,
    not in FastAPI's event loop.
    """

    storage = "sqlite_wal_local_disk"

    def __init__(
        self, path: str, *, clock: Callable[[], float] = time.time,
    ):
        if not isinstance(path, str) or not path or not os.path.isabs(path):
            raise ValueError("SQLite session path must be an explicit absolute path")
        name = Path(path)
        parent = name.parent
        if (
            str(parent.resolve(strict=True)) != str(parent)
            or not stat.S_ISDIR(parent.stat(follow_symlinks=False).st_mode)
        ):
            raise ValueError("SQLite session parent must be a real directory")
        parent_stat = parent.stat(follow_symlinks=False)
        if not hasattr(os, "getuid") or parent_stat.st_uid != os.getuid() or (
            stat.S_IMODE(parent_stat.st_mode) & 0o077
        ):
            raise ValueError("SQLite session parent must be private and owned")
        if not hasattr(os, "O_NOFOLLOW"):
            raise ValueError("SQLite session storage requires no-follow file support")

        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        fd = os.open(path, flags, 0o600)
        try:
            db_stat = os.fstat(fd)
            if (
                not stat.S_ISREG(db_stat.st_mode) or
                db_stat.st_uid != os.getuid() or
                stat.S_IMODE(db_stat.st_mode) != 0o600 or
                db_stat.st_nlink != 1
            ):
                raise ValueError("SQLite session database must be owner-only and regular")
        finally:
            os.close(fd)

        self.path = path
        self._clock = clock
        with closing(self._connect()) as connection:
            # Reject unsupported formats before changing journal mode or DDL.
            marker = connection.execute("PRAGMA user_version").fetchone()[0]
            if marker not in (0, 1, 2):
                raise AuditIntegrityError("Unsupported reference audit schema marker")
            if marker and connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='reference_sessions'"
            ).fetchone() is None:
                raise AuditIntegrityError("Previously initialized session table missing")
            mode = self._enable_wal(connection)
            if str(mode).lower() != "wal":
                raise RuntimeError("SQLite WAL journal is unavailable")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS reference_sessions (
                  session_id TEXT PRIMARY KEY,
                  secret_digest BLOB NOT NULL CHECK(length(secret_digest) = 32),
                  expires_at REAL NOT NULL,
                  version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                  registers_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_reference_session_expiry
                ON reference_sessions(expires_at);
                """
            )
            # For databases created before this feature, import a labeled
            # snapshot of extant sessions, not fabricated historical events.
            init_audit(connection)
            # Serialize schema upgrade across concurrent new-version starters.
            connection.execute("BEGIN IMMEDIATE")
            try:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(reference_sessions)")}
                marker = connection.execute("PRAGMA user_version").fetchone()[0]
                if marker not in (1, 2):
                    raise RuntimeError("Unsupported session schema marker")
                if "owner" not in columns:
                    if marker == 2:
                        raise RuntimeError("Previously initialized ownership column missing")
                    connection.execute("ALTER TABLE reference_sessions ADD COLUMN owner TEXT")
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS idx_reference_session_owner "
                    "ON reference_sessions(owner)"
                )
                connection.execute("PRAGMA user_version=2")
                connection.commit()
            except BaseException:
                connection.rollback()
                raise

    @staticmethod
    def _enable_wal(connection: sqlite3.Connection) -> str:
        """Retry only transient SQLITE_BUSY during concurrent WAL activation."""
        deadline = time.monotonic() + 5.0
        delay = 0.01
        while True:
            try:
                return connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", None)
                if code is None or (code & 0xff) != sqlite3.SQLITE_BUSY:
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise
                time.sleep(min(delay, remaining))
                delay = min(delay * 2, 0.2)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            "file:" + quote(self.path, safe="/") + "?mode=rw",
            uri=True, timeout=5, isolation_level=None
        )
        try:
            connection.execute("PRAGMA busy_timeout=5000")
            connection.execute("PRAGMA synchronous=FULL")
        except BaseException:
            connection.close()
            raise
        return connection

    @staticmethod
    def _prune(connection: sqlite3.Connection, now: float) -> None:
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise RuntimeError("Invalid SQLite reference session clock")
        expired = connection.execute(
            """SELECT session_id, version FROM reference_sessions
               WHERE expires_at <= ? ORDER BY session_id""", (now,),
        ).fetchall()
        for identifier, version in expired:
            append_audit(
                connection, identifier, "expire", version, int(now * 1000),
            )
        connection.execute(
            "DELETE FROM reference_sessions WHERE expires_at <= ?", (now,),
        )

    @staticmethod
    def _authorized(
        connection: sqlite3.Connection, identifier: str, secret: str, owner: str | None = None,
    ) -> tuple[float, int, dict[str, int]]:
        if (
            not isinstance(identifier, str)
            or _SESSION_ID.fullmatch(identifier) is None
            or not isinstance(secret, str)
            or len(secret) != 43
            or not secret.isascii()
        ):
            raise SessionFault(404, "session_unavailable")
        row = connection.execute(
            """SELECT secret_digest, expires_at, version, registers_json, owner
               FROM reference_sessions WHERE session_id = ?""",
            (identifier,),
        ).fetchone()
        if row is None or row[4] != owner:
            raise SessionFault(404, "session_unavailable")
        if type(row[0]) is not bytes or len(row[0]) != 32:
            raise RuntimeError("Corrupt SQLite reference credential digest")
        if not hmac.compare_digest(hashlib.sha256(secret.encode("ascii")).digest(), row[0]):
            raise SessionFault(404, "session_unavailable")
        try:
            raw = row[3]
            if type(raw) is not str or len(raw) > 1024:
                raise ValueError("invalid stored register size")
            def unique(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate stored register")
                    result[key] = value
                return result
            registers = json.loads(raw, object_pairs_hook=unique)
            if (type(registers) is not dict or len(registers) > MAX_LOCAL_REGISTERS
                    or any(type(name) is not str or not re.fullmatch(r"[a-z][a-z0-9_]{0,15}", name, re.ASCII)
                           or type(value) is not int or abs(value) > MAX_ABS_OPERAND
                           for name, value in registers.items())):
                raise ValueError("invalid stored registers")
        except (TypeError, ValueError, RecursionError) as exc:
            # A malformed database must never be reinterpreted as empty state.
            raise RuntimeError("Corrupt SQLite reference register state") from exc
        if (type(row[1]) not in (int, float) or not math.isfinite(row[1])
                or type(row[2]) is not int or row[2] < 0):
            raise RuntimeError("Corrupt SQLite reference session metadata")
        return float(row[1]), row[2], registers

    def _run_transaction(self, operation):
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                value = operation(connection)
                connection.commit()
                return value
            except AuditCapacityError as exc:
                connection.rollback()
                raise SessionFault(507, "reference_audit_full") from exc
            except BaseException:
                connection.rollback()
                raise

    def _create(self, ttl_seconds: int, owner: str | None = None):
        if type(ttl_seconds) is not int or not (
            MIN_TTL_SECONDS <= ttl_seconds <= MAX_TTL_SECONDS
        ):
            raise SessionFault(422, "invalid_session_ttl")

        def create(connection):
            now = self._clock()
            self._prune(connection, now)
            active = connection.execute(
                "SELECT count(*) FROM reference_sessions"
            ).fetchone()[0]
            if active >= MAX_ACTIVE_SESSIONS:
                raise SessionFault(429, "session_capacity_exceeded")
            if owner is not None:
                owned = connection.execute(
                    "SELECT count(*) FROM reference_sessions WHERE owner = ?", (owner,)
                ).fetchone()[0]
                if owned >= MAX_ACTIVE_SESSIONS_PER_OWNER:
                    raise SessionFault(429, "session_owner_capacity_exceeded")
            identifier = secrets.token_urlsafe(18)
            secret = secrets.token_urlsafe(32)
            connection.execute(
                """INSERT INTO reference_sessions
                   (session_id, secret_digest, expires_at, version, registers_json, owner)
                   VALUES (?, ?, ?, 0, ?, ?)""",
                (
                    identifier,
                    hashlib.sha256(secret.encode("ascii")).digest(),
                    now + ttl_seconds,
                    "{}",
                    owner,
                ),
            )
            # Ledger and durable session creation commit together.
            append_audit(connection, identifier, "create", 0, int(now * 1000))
            return {
                "session_id": identifier,
                "session_token": secret,
                "version": 0,
                "expires_in_seconds": ttl_seconds,
                "max_active_sessions": MAX_ACTIVE_SESSIONS,
            }

        return self._run_transaction(create)

    def _inspect(self, identifier: str, secret: str, owner: str | None = None):
        def inspect(connection):
            now = self._clock()
            deadline, version, registers = self._authorized(
                connection, identifier, secret, owner
            )
            if deadline <= now:
                raise SessionFault(404, "session_unavailable")
            return {
                "session_id": identifier,
                "version": version,
                "registers": dict(sorted(registers.items())),
                "expires_in_seconds": max(1, math.ceil(deadline - now)),
            }

        with closing(self._connect()) as connection:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
            try:
                return inspect(connection)
            finally:
                connection.rollback()

    def _execute(
        self, identifier: str, secret: str, source: str,
        expected_version: int, status_provider: Callable[[], dict], owner: str | None = None,
    ):
        def execute(connection):
            now = self._clock()
            self._prune(connection, now)
            _deadline, version, registers = self._authorized(
                connection, identifier, secret, owner
            )
            if type(expected_version) is not int or expected_version < 0:
                raise SessionFault(422, "invalid_expected_version")
            if expected_version != version:
                raise SessionFault(409, "session_version_conflict")
            outcome = run_program(
                source, status_provider, initial_locals=dict(registers)
            )
            changed = connection.execute(
                """UPDATE reference_sessions
                   SET version = version + 1, registers_json = ?
                   WHERE session_id = ? AND version = ?""",
                (
                    json.dumps(
                        outcome["final_locals"], sort_keys=True,
                        separators=(",", ":"), ensure_ascii=True,
                    ),
                    identifier,
                    version,
                ),
            ).rowcount
            if changed != 1:
                raise SessionFault(409, "session_version_conflict")
            # No source, register names/values or credentials enter the ledger.
            append_audit(
                connection, identifier, "execute", version + 1,
                int(now * 1000),
            )
            return {
                **outcome,
                "session_id": identifier,
                "version": version + 1,
            }

        return self._run_transaction(execute)

    def _revoke(self, identifier: str, secret: str, owner: str | None = None):
        def revoke(connection):
            now = self._clock()
            self._prune(connection, now)
            _deadline, version, _registers = self._authorized(
                connection, identifier, secret, owner
            )
            connection.execute(
                "DELETE FROM reference_sessions WHERE session_id = ?",
                (identifier,),
            )
            append_audit(
                connection, identifier, "revoke", version, int(now * 1000),
            )

        self._run_transaction(revoke)

    @staticmethod
    async def _dispatch(operation, *args):
        try:
            return await SQLITE_WORKERS.run(operation, *args)
        except StorageBusy:
            raise SessionFault(503, "reference_storage_busy") from None
        except sqlite3.OperationalError as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            if code is not None and (code & 0xff) == sqlite3.SQLITE_BUSY:
                raise SessionFault(503, "reference_storage_busy") from None
            raise

    async def create(self, ttl_seconds: int = MAX_TTL_SECONDS, *, owner: str | None = None):
        return await self._dispatch(self._create, ttl_seconds, owner)

    async def inspect(self, identifier: str, secret: str, *, owner: str | None = None):
        return await self._dispatch(self._inspect, identifier, secret, owner)

    async def execute(
        self, identifier: str, secret: str, source: str, expected_version: int,
        status_provider: Callable[[], dict], *, owner: str | None = None,
    ):
        return await self._dispatch(
            self._execute, identifier, secret, source, expected_version,
            status_provider, owner,
        )

    async def revoke(self, identifier: str, secret: str, *, owner: str | None = None):
        await self._dispatch(self._revoke, identifier, secret, owner)
