"""Independent NBOS SQLite mutation checkpoint custody and prefix regressions."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from gateway.nbos_sqlite_audit import (
    _digest_session, _event_data, _hash_event, verify_audit,
)
from gateway.nbos_sqlite_checkpoint import (
    CheckpointError, create_checkpoint, verify_checkpoint,
)
from gateway.nbos_sqlite_sessions import SQLiteSessionStore


class SQLiteCheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_dir = root / "db"
        self.external_dir = root / "checkpoint-custody"
        self.db_dir.mkdir(mode=0o700)
        self.external_dir.mkdir(mode=0o700)
        self.db = str(self.db_dir / "sessions.sqlite")
        self.checkpoint = str(self.external_dir / "trusted-head.json")
        self.clock = 1_799_000_000.0
        self.store = SQLiteSessionStore(self.db, clock=lambda: self.clock)

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def status():
        return {"agent_booted": False, "integration_verified": False}

    async def test_checkpoint_anchors_prefix_and_allows_subsequent_commits(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(
            sid, token, "/local.set --name=private --value=79",
            0, self.status,
        )
        before = create_checkpoint(self.db, self.checkpoint)
        self.assertEqual(before["events"], 2)
        self.assertEqual(os.stat(self.checkpoint).st_mode & 0o777, 0o600)
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(verify_audit(conn)["head_hash"], before["head_hash"])
        original = Path(self.checkpoint).read_text(encoding="ascii")
        for private in (sid, token, "/local.set", "private", '"79"'):
            self.assertNotIn(private, original)
        self.assertEqual(
            verify_checkpoint(self.db, self.checkpoint)["current_events"], 2
        )
        await self.store.execute(
            sid, token, "/local.add --name=private --value=1",
            1, self.status,
        )
        await self.store.revoke(sid, token)
        newer = verify_checkpoint(self.db, self.checkpoint)
        self.assertTrue(newer["ok"])
        self.assertEqual(newer["checkpoint_events"], 2)
        self.assertEqual(newer["current_events"], 4)
        self.assertNotEqual(newer["current_head_hash"], before["head_hash"])
        # Checkpoint and verifier never add an audit mutation.
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(verify_audit(conn)["events"], 4)

    async def test_old_snapshot_and_checkpointed_tail_truncation_are_rejected(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        # An older DB snapshot is valid by itself but lacks the trusted head.
        snapshot = str(self.db_dir / "earlier.sqlite")
        with sqlite3.connect(self.db) as original, sqlite3.connect(snapshot) as old:
            original.backup(old)
        await self.store.execute(
            sid, token, "/local.set --name=x --value=9", 0, self.status
        )
        create_checkpoint(self.db, self.checkpoint)
        with sqlite3.connect(snapshot) as old:
            self.assertEqual(verify_audit(old)["events"], 1)
        with self.assertRaises(CheckpointError):
            verify_checkpoint(snapshot, self.checkpoint)
        # Truncating the checkpointed tail also removes the trusted prefix.
        with sqlite3.connect(self.db) as conn:
            conn.execute("DELETE FROM reference_audit WHERE seq=2")
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(verify_audit(conn)["events"], 1)
        with self.assertRaises(CheckpointError):
            verify_checkpoint(self.db, self.checkpoint)

    async def test_coherently_rehashed_database_fails_independent_checkpoint(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(
            sid, token, "/local.set --name=x --value=4", 0, self.status
        )
        create_checkpoint(self.db, self.checkpoint)
        with sqlite3.connect(self.db) as conn:
            # Simulate a privileged local attacker who changes event metadata
            # and correctly recomputes the entire UNKEYED local hash chain.
            fabricated_fingerprint = _digest_session("f" * 24)
            first = _event_data(
                1, fabricated_fingerprint, "create", 0,
                int(self.clock * 1000), "0" * 64
            )
            first_hash = _hash_event(first)
            conn.execute(
                """UPDATE reference_audit
                   SET session_fingerprint=?, entry_hash=? WHERE seq=1""",
                (fabricated_fingerprint, first_hash),
            )
            second = _event_data(
                2, fabricated_fingerprint, "execute", 1,
                int(self.clock * 1000), first_hash
            )
            conn.execute(
                """UPDATE reference_audit
                   SET session_fingerprint=?, previous_hash=?, entry_hash=?
                   WHERE seq=2""",
                (fabricated_fingerprint, first_hash, _hash_event(second)),
            )
        with sqlite3.connect(self.db) as conn:
            self.assertEqual(verify_audit(conn)["events"], 2)
        with self.assertRaisesRegex(CheckpointError, "disagrees"):
            verify_checkpoint(self.db, self.checkpoint)

    async def test_output_is_exclusive_and_external_private_parent_required(self):
        await self.store.create()
        create_checkpoint(self.db, self.checkpoint)
        before = Path(self.checkpoint).read_bytes()
        with self.assertRaises(FileExistsError):
            create_checkpoint(self.db, self.checkpoint)
        self.assertEqual(before, Path(self.checkpoint).read_bytes())
        with self.assertRaises(CheckpointError):
            create_checkpoint(self.db, str(self.db_dir / "same-place.json"))
        weaker = Path(self.temp.name) / "world-accessible"
        weaker.mkdir(mode=0o755)
        with self.assertRaises(CheckpointError):
            create_checkpoint(self.db, str(weaker / "insecure.json"))
        self.assertFalse((weaker / "insecure.json").exists())
        link = self.external_dir / "symlink.json"
        link.symlink_to(self.checkpoint)
        with self.assertRaises(FileExistsError):
            create_checkpoint(self.db, str(link))
        self.assertEqual(before, Path(self.checkpoint).read_bytes())

    async def test_malformed_or_insecure_checkpoints_fail_closed(self):
        await self.store.create()
        create_checkpoint(self.db, self.checkpoint)
        record = json.loads(Path(self.checkpoint).read_text(encoding="ascii"))
        for broken in (
            {**record, "events": 0},
            {**record, "events": True},
            {**record, "head_hash": "x" * 64},
            {**record, "format": "unsupported"},
            {**record, "session_token": "not-allowed"},
        ):
            Path(self.checkpoint).write_text(json.dumps(broken), encoding="ascii")
            with self.assertRaises((CheckpointError, ValueError)):
                verify_checkpoint(self.db, self.checkpoint)
        Path(self.checkpoint).write_text(
            '{"format":"one","format":"two"}', encoding="ascii"
        )
        with self.assertRaises(CheckpointError):
            verify_checkpoint(self.db, self.checkpoint)
        Path(self.checkpoint).write_bytes(b"x" * 1025)
        with self.assertRaises(CheckpointError):
            verify_checkpoint(self.db, self.checkpoint)
        create_content = json.dumps(record)
        Path(self.checkpoint).write_text(create_content, encoding="ascii")
        os.chmod(self.checkpoint, 0o644)
        with self.assertRaises(CheckpointError):
            verify_checkpoint(self.db, self.checkpoint)
        os.chmod(self.checkpoint, 0o600)
        shadow = self.external_dir / "linked.json"
        shadow.symlink_to(self.checkpoint)
        with self.assertRaises(OSError):
            verify_checkpoint(self.db, str(shadow))

    async def test_consistent_online_backup_restores_at_trusted_checkpoint(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(
            sid, token, "/local.set --name=score --value=31",
            0, self.status,
        )
        create_checkpoint(self.db, self.checkpoint)
        restored_path = str(self.db_dir / "restored.sqlite")
        # Use SQLite's online backup API, never a raw main-file copy
        # that could omit in-flight WAL changes.
        with sqlite3.connect(self.db) as source:
            with sqlite3.connect(restored_path) as destination:
                source.backup(destination)
        os.chmod(restored_path, 0o600)
        proof = verify_checkpoint(restored_path, self.checkpoint)
        self.assertEqual(proof["checkpoint_events"], 2)
        self.assertEqual(proof["current_events"], 2)
        recovered = SQLiteSessionStore(
            restored_path, clock=lambda: self.clock
        )
        inspected = await recovered.inspect(sid, token)
        self.assertEqual(inspected["version"], 1)
        self.assertEqual(inspected["registers"], {"score": 31})
        resumed = await recovered.execute(
            sid, token, "/local.add --name=score --value=2",
            1, self.status,
        )
        self.assertEqual(resumed["version"], 2)
        self.assertEqual(resumed["final_locals"], {"score": 33})
        self.assertEqual(
            verify_checkpoint(restored_path, self.checkpoint)["current_events"], 3
        )

    async def test_cli_snapshot_and_verify_are_reproducible(self):
        created = await self.store.create()
        commands = [
            [sys.executable, "-m", "gateway.nbos_sqlite_checkpoint",
             "create", self.db, self.checkpoint],
            [sys.executable, "-m", "gateway.nbos_sqlite_checkpoint",
             "verify", self.db, self.checkpoint],
        ]
        for command in commands:
            run = subprocess.run(
                command,
                cwd=str(Path(__file__).resolve().parents[1]),
                text=True, capture_output=True, timeout=15,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            reported = json.loads(run.stdout)
            self.assertTrue(reported["ok"])
            self.assertNotIn(created["session_token"], run.stdout)
            self.assertNotIn(created["session_id"], run.stdout)
        again = subprocess.run(
            commands[0], cwd=str(Path(__file__).resolve().parents[1]),
            text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(again.returncode, 1)
        self.assertNotIn(self.db, again.stderr)
        self.assertNotIn(self.checkpoint, again.stderr)


if __name__ == "__main__":
    unittest.main()
