"""Scoped capacity and ownership-schema compatibility regressions."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from gateway.nbos_sessions import (
    MAX_ACTIVE_SESSIONS, MAX_ACTIVE_SESSIONS_PER_OWNER, SessionFault, SessionStore,
)
from gateway.nbos_sqlite_audit import AuditIntegrityError, verify_audit
from gateway.nbos_sqlite_sessions import SQLiteSessionStore


class CapacityTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, stores, clock):
        results = await asyncio.gather(*(
            stores[i % len(stores)].create(30, owner="alpha")
            for i in range(MAX_ACTIVE_SESSIONS_PER_OWNER + 4)
        ), return_exceptions=True)
        accepted = [r for r in results if isinstance(r, dict)]
        denied = [r for r in results if isinstance(r, SessionFault)]
        self.assertEqual(len(accepted), MAX_ACTIVE_SESSIONS_PER_OWNER)
        self.assertEqual(len(denied), 4)
        self.assertTrue(all((e.status, e.code) ==
                            (429, "session_owner_capacity_exceeded") for e in denied))
        await stores[0].create(30, owner="beta")
        victim = accepted[0]
        await stores[-1].revoke(victim["session_id"], victim["session_token"], owner="alpha")
        await stores[0].create(30, owner="alpha")
        clock[0] += 31
        for _ in range(MAX_ACTIVE_SESSIONS_PER_OWNER):
            await stores[0].create(30, owner="alpha")
        with self.assertRaises(SessionFault) as denied:
            await stores[-1].create(30, owner="alpha")
        self.assertEqual(denied.exception.code, "session_owner_capacity_exceeded")

    async def test_concurrent_memory_allocation_and_recovery(self):
        clock = [1000]
        await self.exercise([SessionStore(clock=lambda: clock[0])], clock)

    async def test_global_limit_and_legacy_capacity_unchanged(self):
        store = SessionStore()
        for _ in range(MAX_ACTIVE_SESSIONS):
            await store.create()
        with self.assertRaises(SessionFault) as denied:
            await store.create(owner="alpha")
        self.assertEqual(denied.exception.code, "session_capacity_exceeded")

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
    async def test_concurrent_sqlite_instances_and_audit_atomicity(self):
        clock = [1000]
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            stores = [SQLiteSessionStore(path, clock=lambda: clock[0]) for _ in range(2)]
            await self.exercise(stores, clock)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
                self.assertTrue(verify_audit(db)["ok"])
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM reference_audit WHERE action='create'"
                ).fetchone()[0], 2 * MAX_ACTIVE_SESSIONS_PER_OWNER + 2)
                self.assertEqual(db.execute(
                    "SELECT count(*) FROM reference_sessions"
                ).fetchone()[0], MAX_ACTIVE_SESSIONS_PER_OWNER)


@unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
class SchemaTests(unittest.TestCase):
    def test_marker_one_migrates_and_marker_two_survives_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA user_version=1")
                db.commit()
            SQLiteSessionStore(path)
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
                self.assertIn("idx_reference_session_owner", {
                    row[1] for row in db.execute("PRAGMA index_list(reference_sessions)")
                })
                self.assertTrue(verify_audit(db)["ok"])

    def test_missing_owner_column_at_marker_two_is_not_recreated(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                db.execute("DROP INDEX idx_reference_session_owner")
                db.execute("ALTER TABLE reference_sessions DROP COLUMN owner")
                db.commit()
            with self.assertRaisesRegex(RuntimeError, "ownership column missing"):
                SQLiteSessionStore(path)

    def test_future_schema_version_is_rejected_without_downgrade(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                db.execute("PRAGMA user_version=3")
                db.commit()
            with self.assertRaises(AuditIntegrityError):
                SQLiteSessionStore(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
