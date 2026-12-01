"""Reproducible SQLite reference-session recovery and atomicity checks."""

import asyncio
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from gateway.nbcl_subset import SubsetSyntaxError
from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_audit import verify_audit
from gateway.nbos_sqlite_sessions import SQLiteSessionStore


class SQLiteSessionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "sessions.sqlite")
        self.now = 1_799_000_000.0
        self.store = SQLiteSessionStore(self.path, clock=lambda: self.now)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def status():
        return {"agent_booted": False, "integration_verified": False}

    async def test_persists_authorized_values_across_store_recreation(self):
        created = await self.store.create(120)
        sid, token = created["session_id"], created["session_token"]
        result = await self.store.execute(
            sid, token, "/local.set --name=score --value=12\n"
                        "/local.add --name=score --value=7", 0, self.status
        )
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["final_locals"], {"score": 19})
        reopened = SQLiteSessionStore(self.path, clock=lambda: self.now)
        view = await reopened.inspect(sid, token)
        self.assertEqual(view["version"], 1)
        self.assertEqual(view["registers"], {"score": 19})
        second = await reopened.execute(
            sid, token, "/local.add --name=score --value=-3\n"
                        "/local.get --name=score", 1, self.status
        )
        self.assertEqual(second["version"], 2)
        self.assertEqual(second["final_locals"], {"score": 16})
        self.assertEqual(
            (await self.store.inspect(sid, token))["registers"],
            {"score": 16},
        )

    async def test_two_store_instances_serialize_competing_writes(self):
        created = await self.store.create()
        sid, secret = created["session_id"], created["session_token"]
        another = SQLiteSessionStore(self.path, clock=lambda: self.now)
        outcomes = await asyncio.gather(
            self.store.execute(
                sid, secret, "/local.set --name=x --value=11", 0, self.status
            ),
            another.execute(
                sid, secret, "/local.set --name=x --value=22", 0, self.status
            ),
            return_exceptions=True,
        )
        winners = [x for x in outcomes if isinstance(x, dict)]
        losers = [x for x in outcomes if isinstance(x, SessionFault)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(losers), 1)
        self.assertEqual(losers[0].status, 409)
        info = await self.store.inspect(sid, secret)
        self.assertEqual(info["version"], 1)
        self.assertIn(info["registers"]["x"], (11, 22))

    async def test_failed_program_reverts_even_preexisting_state(self):
        created = await self.store.create()
        sid, secret = created["session_id"], created["session_token"]
        await self.store.execute(
            sid, secret, "/local.set --name=x --value=1000000",
            0, self.status,
        )
        with self.assertRaises(SubsetSyntaxError):
            await self.store.execute(
                sid, secret, "/status\n/local.add --name=x --value=1",
                1, self.status,
            )
        with self.assertRaises(SessionFault) as conflict:
            await self.store.execute(
                sid, secret, "/local.set --name=x --value=1", 0, self.status
            )
        self.assertEqual(conflict.exception.status, 409)
        recovered = SQLiteSessionStore(self.path, clock=lambda: self.now)
        info = await recovered.inspect(sid, secret)
        self.assertEqual(info["version"], 1)
        self.assertEqual(info["registers"], {"x": 1000000})

    async def test_expiry_and_revocation_survive_reopen(self):
        created = await self.store.create(30)
        sid, secret = created["session_id"], created["session_token"]
        self.now += 29.25
        reopened = SQLiteSessionStore(self.path, clock=lambda: self.now)
        self.assertEqual(
            (await reopened.inspect(sid, secret))["expires_in_seconds"], 1
        )
        self.now += 0.75
        with self.assertRaises(SessionFault) as expired:
            await reopened.inspect(sid, secret)
        self.assertEqual(expired.exception.status, 404)
        other = await self.store.create()
        await reopened.revoke(other["session_id"], other["session_token"])
        with self.assertRaises(SessionFault):
            await self.store.inspect(other["session_id"], other["session_token"])

    async def test_private_file_permissions_and_token_digest(self):
        created = await self.store.create()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(self.temp.name).st_mode & 0o777, 0o700)
        with sqlite3.connect(self.path) as db:
            row = db.execute(
                "SELECT secret_digest, registers_json FROM reference_sessions "
                "WHERE session_id = ?", (created["session_id"],),
            ).fetchone()
        self.assertEqual(len(row[0]), 32)
        self.assertNotIn(created["session_token"], row[1])
        with self.assertRaises(SessionFault):
            await self.store.inspect(created["session_id"], "x" * 43)

    async def test_path_failures_do_not_fallback_silently(self):
        with self.assertRaises(ValueError):
            SQLiteSessionStore("relative.sqlite")
        with self.assertRaises(FileNotFoundError):
            SQLiteSessionStore(str(Path(self.temp.name) / "missing" / "x.db"))
        link = Path(self.temp.name) / "symlink.sqlite"
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            SQLiteSessionStore(str(link))
        os.chmod(self.path, 0o644)
        with self.assertRaises(ValueError):
            SQLiteSessionStore(self.path)
        os.chmod(self.path, 0o600)

    async def test_weak_directory_permissions_cannot_hold_database(self):
        parent = Path(self.temp.name) / "world-accessible"
        parent.mkdir(mode=0o755)
        with self.assertRaises(ValueError):
            SQLiteSessionStore(str(parent / "bad.sqlite"))
        self.assertFalse((parent / "bad.sqlite").exists())

    async def test_crash_inside_precommit_does_not_write_partial_transaction(self):
        """Kill a different Python process inside /status before its SQL commit."""
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(
            sid, token, "/local.set --name=x --value=7", 0, self.status
        )
        child_source = r"""
import asyncio, json, os, sys
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
request=json.loads(sys.stdin.read())
store=SQLiteSessionStore(request["path"])
def crash():
    os._exit(71)
asyncio.run(store.execute(
    request["id"], request["token"],
    "/local.add --name=x --value=4\n/status",
    1, crash
))
"""
        outcome = subprocess.run(
            [sys.executable, "-c", child_source],
            input=json.dumps({
                "path": self.path, "id": sid, "token": token
            }),
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=20,
        )
        self.assertEqual(outcome.returncode, 71, outcome.stderr[-300:])
        # WAL rollback is observable after an entirely new connection.
        fresh = SQLiteSessionStore(self.path)
        view = await fresh.inspect(sid, token)
        self.assertEqual(view["version"], 1)
        self.assertEqual(view["registers"], {"x": 7})
        # The forced-exit writer cannot leave a phantom audit success event.
        with sqlite3.connect(self.path) as connection:
            journal = verify_audit(connection)
            names = [
                row[0] for row in connection.execute(
                    "SELECT action FROM reference_audit ORDER BY seq"
                )
            ]
        self.assertEqual(journal["events"], 2)
        self.assertEqual(names, ["create", "execute"])

    async def test_database_capacity_is_global_across_instances(self):
        for _ in range(32):
            await self.store.create(30)
        second = SQLiteSessionStore(self.path, clock=lambda: self.now)
        with self.assertRaises(SessionFault) as full:
            await second.create()
        self.assertEqual(full.exception.status, 429)
        self.now += 30
        new = await second.create()
        self.assertEqual(new["version"], 0)
        with sqlite3.connect(self.path) as db:
            count = db.execute(
                "SELECT count(*) FROM reference_sessions"
            ).fetchone()[0]
        self.assertEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
