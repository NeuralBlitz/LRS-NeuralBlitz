"""Identity ownership is independent of route grants and session secrets."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import httpx
from gateway.nbos_sessions import SessionFault, SessionStore
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.service_identity import REGISTRY_ENV


class SessionOwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def exercise(self, store):
        record = await store.create(120, owner="alpha")
        sid, token = record["session_id"], record["session_token"]
        for owner in ("beta", None):
            for operation in (
                lambda: store.inspect(sid, token, owner=owner),
                lambda: store.execute(sid, token, "/status", 0, dict, owner=owner),
                lambda: store.revoke(sid, token, owner=owner),
            ):
                with self.assertRaises(SessionFault) as denied:
                    await operation()
                self.assertEqual((denied.exception.status, denied.exception.code),
                                 (404, "session_unavailable"))
        with self.assertRaises(SessionFault):
            await store.inspect(sid, "x" * 43, owner="alpha")
        self.assertEqual((await store.inspect(sid, token, owner="alpha"))["version"], 0)
        self.assertEqual((await store.execute(sid, token, "/status", 0, dict,
                                              owner="alpha"))["version"], 1)
        await store.revoke(sid, token, owner="alpha")
        with self.assertRaises(SessionFault):
            await store.inspect(sid, token, owner="alpha")

        legacy = await store.create(120)
        with self.assertRaises(SessionFault):
            await store.inspect(legacy["session_id"], legacy["session_token"], owner="alpha")
        self.assertEqual((await store.inspect(legacy["session_id"],
                                             legacy["session_token"]))["version"], 0)

    async def test_memory_ownership(self):
        await self.exercise(SessionStore())

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX SQLite custody required")
    async def test_sqlite_ownership_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            store = SQLiteSessionStore(path)
            await self.exercise(store)
            record = await store.create(120, owner="alpha")
            reopened = SQLiteSessionStore(path)
            sid, token = record["session_id"], record["session_token"]
            self.assertEqual((await reopened.inspect(sid, token, owner="alpha"))["version"], 0)
            with self.assertRaises(SessionFault):
                await reopened.inspect(sid, token, owner="beta")

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX SQLite custody required")
    async def test_legacy_schema_migration_does_not_adopt_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sessions.sqlite"
            path.touch(mode=0o600)
            with sqlite3.connect(path) as db:
                db.execute("""CREATE TABLE reference_sessions (
                    session_id TEXT PRIMARY KEY, secret_digest BLOB NOT NULL,
                    expires_at REAL NOT NULL, version INTEGER NOT NULL,
                    registers_json TEXT NOT NULL)""")
                db.execute("INSERT INTO reference_sessions VALUES (?, ?, ?, 0, '{}')",
                           ("s" * 24, hashlib.sha256(b"t" * 43).digest(), 2000))
            store = SQLiteSessionStore(str(path), clock=lambda: 1000)
            self.assertEqual((await store.inspect("s" * 24, "t" * 43))["version"], 0)
            with self.assertRaises(SessionFault):
                await store.inspect("s" * 24, "t" * 43, owner="alpha")

    async def test_http_principal_cannot_be_overridden_by_identity_header(self):
        from gateway.nbos_reference import app
        caps = ["session.create", "session.read", "session.execute", "session.revoke"]
        tokens = {"alpha": "a" * 43, "beta": "b" * 43}
        registry = {name: {"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                           "capabilities": caps} for name, token in tokens.items()}
        previous = app.state.session_store
        app.state.session_store = SessionStore()
        try:
            with patch.dict(os.environ, {REGISTRY_ENV: json.dumps(registry)}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                             base_url="http://test") as client:
                    created = await client.post("/sessions", json={},
                                                headers={"Authorization": "Bearer " + tokens["alpha"]})
                    self.assertEqual(created.status_code, 201)
                    record = created.json()
                    url = "/sessions/" + record["session_id"]
                    headers = {"Authorization": "Bearer " + tokens["beta"],
                               "X-NBOS-Session-Token": record["session_token"],
                               "X-Service-Identity": "alpha"}
                    self.assertEqual((await client.get(url, headers=headers)).status_code, 404)
                    self.assertEqual((await client.post(url + "/execute", headers=headers,
                        json={"source": "/status", "expected_version": 0})).status_code, 404)
                    self.assertEqual((await client.delete(url, headers=headers)).status_code, 404)
                    headers["Authorization"] = "Bearer " + tokens["alpha"]
                    self.assertEqual((await client.get(url, headers=headers)).status_code, 200)
        finally:
            app.state.session_store = previous
