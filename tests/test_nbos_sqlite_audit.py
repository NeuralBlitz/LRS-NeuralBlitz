"""SQLite NBOS mutation-ledger regression: atomicity, secrets, and integrity."""

import asyncio
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_audit import (
    AuditIntegrityError, GENESIS, init_audit, verify_audit,
)
from gateway.nbos_sqlite_sessions import SQLiteSessionStore


class SQLiteAuditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp.name) / "reference.db")
        self.now = 1_799_000_000.0
        self.store = SQLiteSessionStore(self.db, clock=lambda: self.now)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def status():
        return {"agent_booted": False}

    def journal(self):
        with sqlite3.connect(self.db) as db:
            return db.execute(
                """SELECT seq, session_fingerprint, action, version,
                          timestamp_ms, previous_hash, entry_hash
                   FROM reference_audit ORDER BY seq"""
            ).fetchall()

    def verified(self):
        with sqlite3.connect(self.db) as db:
            return verify_audit(db)

    async def test_create_execute_revoke_are_ordered_and_exclude_sensitive_data(self):
        created = await self.store.create(120)
        sid, token = created["session_id"], created["session_token"]
        source = "/local.set --name=private_data --value=372"
        result = await self.store.execute(sid, token, source, 0, self.status)
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["final_locals"], {"private_data": 372})
        await self.store.revoke(sid, token)
        events = self.journal()
        self.assertEqual([event[2] for event in events],
                         ["create", "execute", "revoke"])
        self.assertEqual([event[3] for event in events], [0, 1, 1])
        self.assertEqual([event[0] for event in events], [1, 2, 3])
        self.assertEqual(events[0][5], GENESIS)
        self.assertEqual(events[1][5], events[0][6])
        self.assertEqual(events[2][5], events[1][6])
        self.assertEqual(events[0][1], hashlib.sha256(sid.encode()).hexdigest())
        serialized = repr(events)
        for forbidden in (token, sid, "private_data", source):
            self.assertNotIn(forbidden, serialized)
        check = self.verified()
        self.assertEqual(check["events"], 3)
        self.assertEqual(check["head_hash"], events[-1][-1])

    async def test_invalid_program_conflict_and_wrong_token_add_no_events(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(sid, token,
            "/local.set --name=x --value=1000000", 0, self.status)
        starting = self.verified()
        with self.assertRaisesRegex(Exception, "line"):
            await self.store.execute(sid, token,
                "/local.add --name=x --value=1", 1, self.status)
        with self.assertRaises(SessionFault) as stale:
            await self.store.execute(sid, token, "/status", 0, self.status)
        self.assertEqual(stale.exception.status, 409)
        with self.assertRaises(SessionFault) as unauthorized:
            await self.store.revoke(sid, "x" * 43)
        self.assertEqual(unauthorized.exception.status, 404)
        self.assertEqual(self.verified(), starting)
        info = await self.store.inspect(sid, token)
        self.assertEqual(info["version"], 1)
        self.assertEqual(info["registers"], {"x": 1000000})

    async def test_prune_logs_expiry_before_removing_old_session(self):
        expired = await self.store.create(30)
        self.now += 30
        live = await self.store.create(120)
        journal = self.journal()
        self.assertEqual(
            [row[2] for row in journal],
            ["create", "expire", "create"],
        )
        self.assertEqual(journal[1][1], hashlib.sha256(
            expired["session_id"].encode()
        ).hexdigest())
        with self.assertRaises(SessionFault):
            await self.store.inspect(
                expired["session_id"], expired["session_token"]
            )
        self.assertEqual((await self.store.inspect(
            live["session_id"], live["session_token"]
        ))["version"], 0)
        self.assertEqual(self.verified()["events"], 3)

    async def test_audit_capacity_fails_closed_without_mutating_session(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        with patch("gateway.nbos_sqlite_audit.AUDIT_LIMIT", 1):
            with self.assertRaises(SessionFault) as full:
                await self.store.execute(
                    sid, token, "/local.set --name=x --value=7",
                    0, self.status,
                )
        self.assertEqual(full.exception.status, 507)
        self.assertEqual(full.exception.code, "reference_audit_full")
        self.assertEqual(self.verified()["events"], 1)
        recovered = SQLiteSessionStore(self.db, clock=lambda: self.now)
        status = await recovered.inspect(sid, token)
        self.assertEqual(status["version"], 0)
        self.assertEqual(status["registers"], {})

    async def test_integrity_verifier_detects_mutated_event_and_broken_link(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(sid, token, "/status", 0, self.status)
        self.assertEqual(self.verified()["events"], 2)
        with sqlite3.connect(self.db) as db:
            db.execute(
                "UPDATE reference_audit SET version = 777 WHERE seq = 1"
            )
        with self.assertRaises(AuditIntegrityError):
            self.verified()
        with sqlite3.connect(self.db) as db:
            db.execute(
                "UPDATE reference_audit SET version = 0 WHERE seq = 1"
            )
            db.execute(
                "UPDATE reference_audit SET previous_hash = ? WHERE seq = 2",
                ("a" * 64,),
            )
        with self.assertRaises(AuditIntegrityError):
            self.verified()

    async def test_existing_db_is_labeled_import_without_fake_history(self):
        # Synthesize a true pre-audit SQLite store with no ledger and the
        # default schema marker, not an artificially deleted installed log.
        legacy = str(Path(self.temp.name) / "legacy.sqlite")
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        with sqlite3.connect(legacy) as db:
            db.execute("""
                CREATE TABLE reference_sessions (
                  session_id TEXT PRIMARY KEY,
                  secret_digest BLOB NOT NULL CHECK(length(secret_digest) = 32),
                  expires_at REAL NOT NULL,
                  version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                  registers_json TEXT NOT NULL
                )
            """)
            db.execute(
                """INSERT INTO reference_sessions
                   (session_id, secret_digest, expires_at, version, registers_json)
                   VALUES (?, ?, ?, ?, ?)""",
                (sid, hashlib.sha256(token.encode()).digest(),
                 self.now + 120, 1, '{"x":12}'),
            )
        # The real reference store intentionally refuses SQLite databases
        # made with the caller's typical permissive 0644 default umask.
        # A valid legacy fixture must satisfy the established 0600 contract.
        import os
        os.chmod(legacy, 0o600)
        restored = SQLiteSessionStore(legacy, clock=lambda: self.now)
        with sqlite3.connect(legacy) as db:
            events = db.execute(
                "SELECT action, version, timestamp_ms FROM reference_audit"
            ).fetchall()
            summary = verify_audit(db)
            marker = db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(events, [("import_existing", 1, 0)])
        self.assertEqual(summary["events"], 1)
        self.assertEqual(marker, 1)
        self.assertEqual(
            (await restored.inspect(sid, token))["registers"], {"x": 12}
        )

    def test_wal_activation_retries_busy_but_not_other_errors(self):
        from unittest.mock import Mock
        connection = Mock()
        busy = sqlite3.OperationalError("database is locked")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        cursor = Mock()
        cursor.fetchone.return_value = ("wal",)
        connection.execute.side_effect = [busy, busy, cursor]
        with patch("gateway.nbos_sqlite_sessions.time.sleep") as sleep:
            self.assertEqual(SQLiteSessionStore._enable_wal(connection), "wal")
        self.assertEqual(connection.execute.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        corrupt = sqlite3.OperationalError("corrupt")
        corrupt.sqlite_errorcode = sqlite3.SQLITE_CORRUPT
        connection.reset_mock()
        connection.execute.side_effect = corrupt
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteSessionStore._enable_wal(connection)
        self.assertEqual(connection.execute.call_count, 1)

    def test_wal_activation_fails_when_retry_budget_expires(self):
        from unittest.mock import Mock
        connection = Mock()
        busy = sqlite3.OperationalError("database is locked")
        busy.sqlite_errorcode = sqlite3.SQLITE_BUSY
        connection.execute.side_effect = busy
        with patch("gateway.nbos_sqlite_sessions.time.monotonic",
                   side_effect=[10.0, 15.0]):
            with self.assertRaises(sqlite3.OperationalError):
                SQLiteSessionStore._enable_wal(connection)
        self.assertEqual(connection.execute.call_count, 1)

    async def test_two_processes_import_legacy_state_exactly_once(self):
        # Both processes initialize the same pre-audit SQLite DB
        # concurrently. Schema detection must occur under BEGIN IMMEDIATE.
        import os
        legacy = str(Path(self.temp.name) / "legacy-race.sqlite")
        with sqlite3.connect(legacy) as db:
            db.execute("""
                CREATE TABLE reference_sessions (
                  session_id TEXT PRIMARY KEY,
                  secret_digest BLOB NOT NULL CHECK(length(secret_digest) = 32),
                  expires_at REAL NOT NULL,
                  version INTEGER NOT NULL DEFAULT 0 CHECK(version >= 0),
                  registers_json TEXT NOT NULL
                )
            """)
            db.execute(
                """INSERT INTO reference_sessions
                   (session_id, secret_digest, expires_at, version, registers_json)
                   VALUES (?, ?, ?, ?, ?)""",
                ("r" * 24, hashlib.sha256(b"private-test-secret").digest(),
                 self.now + 300, 3, '{"counter":44}'),
            )
        os.chmod(legacy, 0o600)
        script = (
            "import sys\n"
            "from gateway.nbos_sqlite_sessions import SQLiteSessionStore\n"
            "SQLiteSessionStore(sys.argv[1])\n"
            "print('initialized')\n"
        )
        async def initialize():
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-c", script, legacy,
                cwd=str(Path(__file__).resolve().parents[1]),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                out, err = await asyncio.wait_for(child.communicate(), timeout=15)
                return child.returncode, out, err
            finally:
                if child.returncode is None:
                    try:
                        child.kill()
                    except ProcessLookupError:
                        pass
                    await child.communicate()

        # Collect both child results before asserting either succeeded.
        # A failing child must not leave its sibling and pipes uncollected.
        results = await asyncio.gather(initialize(), initialize(),
                                       return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
            code, out, err = result
            self.assertEqual(code, 0, err.decode()[-300:])
            self.assertEqual(out.strip(), b"initialized")
        with sqlite3.connect(legacy) as db:
            rows = db.execute(
                "SELECT action, version FROM reference_audit ORDER BY seq"
            ).fetchall()
            summary = verify_audit(db)
            marker = db.execute("PRAGMA user_version").fetchone()[0]
        self.assertEqual(rows, [("import_existing", 3)])
        self.assertEqual(summary["events"], 1)
        self.assertEqual(marker, 1)

    async def test_missing_previously_installed_audit_fails_startup(self):
        created = await self.store.create()
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            db.execute("DROP TABLE reference_audit")
        with self.assertRaisesRegex(
            AuditIntegrityError, "Previously initialized audit table missing"
        ):
            SQLiteSessionStore(self.db, clock=lambda: self.now)
        self.assertEqual(len(created["session_token"]), 43)

    async def test_tampered_audit_fails_startup(self):
        await self.store.create()
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE reference_audit SET action='revoke' WHERE seq=1")
        with self.assertRaises(AuditIntegrityError):
            SQLiteSessionStore(self.db, clock=lambda: self.now)

    async def test_separate_process_writers_produce_one_execute_event(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        script = r"""
import asyncio, json, sys
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
data=json.loads(sys.stdin.read())
s=SQLiteSessionStore(data["path"], clock=lambda: data["now"])
try:
    result=asyncio.run(s.execute(
        data["sid"],data["token"],
        "/local.set --name=x --value="+str(data["value"]),
        0,lambda: {}
    ))
    print(json.dumps({"status":200,"version":result["version"]}))
except SessionFault as exc:
    print(json.dumps({"status":exc.status}))
"""
        async def writer(value):
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-c", script,
                cwd=str(Path(__file__).resolve().parents[1]),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            data = json.dumps({
                "path": self.db, "sid": sid, "token": token,
                "value": value, "now": self.now,
            }).encode()
            stdout, stderr = await asyncio.wait_for(
                child.communicate(data), timeout=15
            )
            self.assertEqual(child.returncode, 0, stderr.decode()[-300:])
            return json.loads(stdout)
        results = await asyncio.gather(writer(11), writer(22))
        self.assertEqual(sorted(x["status"] for x in results), [200, 409])
        events = self.journal()
        self.assertEqual([row[2] for row in events], ["create", "execute"])
        self.assertEqual(self.verified()["events"], 2)
        info = await self.store.inspect(sid, token)
        self.assertEqual(info["version"], 1)
        self.assertIn(info["registers"]["x"], (11, 22))

    async def test_hash_verification_cli_is_read_only(self):
        created = await self.store.create()
        before = self.verified()
        command = subprocess.run(
            [sys.executable, "-m", "gateway.nbos_sqlite_audit", self.db],
            cwd=str(Path(__file__).resolve().parents[1]),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=10,
        )
        self.assertEqual(command.returncode, 0, command.stderr)
        self.assertEqual(json.loads(command.stdout), before)
        self.assertNotIn(created["session_token"], command.stdout)
        self.assertNotIn(created["session_id"], command.stdout)
        self.assertEqual(self.verified(), before)


if __name__ == "__main__":
    unittest.main()
