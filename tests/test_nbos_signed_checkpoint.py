"""Independent Ed25519 checkpoint signature verification (Python 3.11/Linux)."""

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from gateway.nbos_sqlite_checkpoint import create_checkpoint
from gateway.nbos_sqlite_audit import verify_audit
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_signed_checkpoint import (
    SignatureError, generate_keys, sign_checkpoint, verify_signed_checkpoint,
)

PASSPHRASE = "offline-only-test-passphrase-separate-from-file-2026"


class SignedCheckpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_dir = root / "db"
        self.custody = root / "hand-off"
        self.keydir = root / "keys"
        for directory in (self.db_dir, self.custody, self.keydir):
            directory.mkdir(mode=0o700)
        self.db = str(self.db_dir / "reference.db")
        self.cp = str(self.custody / "checkpoint.json")
        self.sig = str(self.custody / "checkpoint.sig.json")
        self.private = str(self.keydir / "signing-private.pem")
        self.public = str(self.keydir / "trusted-public.pem")
        self.store = SQLiteSessionStore(
            self.db, clock=lambda: 1_799_000_000.0,
        )
        self.passpatch = patch.dict(
            os.environ, {"LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE": PASSPHRASE}
        )
        self.passpatch.start()

    def tearDown(self):
        self.passpatch.stop()
        self.temp.cleanup()

    async def make_signed(self):
        created = await self.store.create()
        await self.store.execute(
            created["session_id"], created["session_token"],
            "/local.set --name=confidential --value=37", 0, lambda: {},
        )
        checkpoint = create_checkpoint(self.db, self.cp)
        keys = generate_keys(self.private, self.public)
        signed = sign_checkpoint(self.db, self.cp, self.private, self.sig)
        return created, checkpoint, keys, signed

    async def test_sign_and_verify_with_separate_public_key_and_future_appends(self):
        created, checkpoint, keys, signed = await self.make_signed()
        self.assertEqual(keys, signed)
        self.assertEqual(Path(self.private).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(self.public).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(self.sig).stat().st_mode & 0o777, 0o600)
        raw_private = Path(self.private).read_bytes()
        self.assertIn(b"BEGIN ENCRYPTED PRIVATE KEY", raw_private)
        self.assertNotIn(PASSPHRASE.encode(), raw_private)
        for data in (Path(self.cp).read_bytes(), Path(self.sig).read_bytes()):
            for forbidden in (
                created["session_id"].encode(),
                created["session_token"].encode(),
                b"confidential",
            ):
                self.assertNotIn(forbidden, data)
        proof = verify_signed_checkpoint(
            self.db, self.cp, self.public, self.sig
        )
        self.assertEqual(proof["public_key_sha256"], keys["public_key_sha256"])
        self.assertEqual(proof["checkpoint_events"], 2)
        self.assertEqual(proof["current_events"], 2)
        await self.store.revoke(created["session_id"], created["session_token"])
        proof2 = verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)
        self.assertEqual(proof2["current_events"], 3)
        self.assertTrue(proof2["signature_verified"])

    async def test_verification_uses_only_the_authenticated_checkpoint_record(self):
        await self.make_signed()
        from gateway import nbos_signed_checkpoint as signer
        from gateway import nbos_sqlite_checkpoint as checkpoint_module
        original = checkpoint_module._read_checkpoint
        with patch.object(signer, "_read_checkpoint", wraps=original) as signed_read:
            with patch.object(checkpoint_module, "_read_checkpoint",
                              side_effect=AssertionError("unexpected second read")):
                proof = verify_signed_checkpoint(
                    self.db, self.cp, self.public, self.sig
                )
        self.assertTrue(proof["signature_verified"])
        self.assertEqual(signed_read.call_count, 1)

    async def test_signing_checks_the_same_record_it_signs(self):
        await self.make_signed()
        from gateway import nbos_signed_checkpoint as signer
        from gateway import nbos_sqlite_checkpoint as checkpoint_module
        original = checkpoint_module._read_checkpoint
        with patch.object(signer, "_read_checkpoint", wraps=original) as signed_read:
            with patch.object(checkpoint_module, "_read_checkpoint",
                              side_effect=AssertionError("unexpected second read")):
                result = sign_checkpoint(
                    self.db, self.cp, self.private,
                    str(self.custody / "second.sig.json"),
                )
        self.assertTrue(result["ok"])
        self.assertEqual(signed_read.call_count, 1)

    async def test_tampered_checkpoint_rejected_even_when_database_matches_forgery(self):
        await self.make_signed()
        record = json.loads(Path(self.cp).read_text(encoding="ascii"))
        record["created_unix_ms"] += 1
        Path(self.cp).write_text(json.dumps(record), encoding="ascii")
        with self.assertRaisesRegex(SignatureError, "signature invalid"):
            verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)

    async def test_wrong_trusted_public_key_or_envelope_fingerprint_fails(self):
        await self.make_signed()
        other_private = str(self.keydir / "other-private.pem")
        other_public = str(self.keydir / "other-public.pem")
        generate_keys(other_private, other_public)
        with self.assertRaises(SignatureError):
            verify_signed_checkpoint(self.db, self.cp, other_public, self.sig)
        original = json.loads(Path(self.sig).read_text())
        original["public_key_sha256"] = "b" * 64
        Path(self.sig).write_text(json.dumps(original))
        with self.assertRaises(SignatureError):
            verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)

    async def test_wrong_passphrase_or_insecure_private_key_rejected(self):
        await self.make_signed()
        second_sig = str(self.custody / "second.sig.json")
        with patch.dict(
            os.environ, {"LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE": "wrong-password-which-is-long"}
        ):
            with self.assertRaises(ValueError):
                sign_checkpoint(self.db, self.cp, self.private, second_sig)
        self.assertFalse(Path(second_sig).exists())
        os.chmod(self.private, 0o644)
        with self.assertRaises(SignatureError):
            sign_checkpoint(self.db, self.cp, self.private, second_sig)
        os.chmod(self.private, 0o600)
        with patch.dict(os.environ, {"LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE": ""}):
            with self.assertRaises(SignatureError):
                sign_checkpoint(self.db, self.cp, self.private, second_sig)

    async def test_signature_custody_is_private_exclusive_and_no_follow(self):
        await self.make_signed()
        second_sig = str(self.custody / "new.sig.json")
        with self.assertRaises(FileExistsError):
            sign_checkpoint(self.db, self.cp, self.private, self.sig)
        weaker = Path(self.temp.name) / "weak-dir"
        weaker.mkdir(mode=0o755)
        with self.assertRaises(SignatureError):
            sign_checkpoint(
                self.db, self.cp, self.private, str(weaker / "bad.json"),
            )
        self.assertFalse((weaker / "bad.json").exists())
        symlink = self.custody / "linked.sig.json"
        symlink.symlink_to(self.sig)
        with self.assertRaises(FileExistsError):
            sign_checkpoint(self.db, self.cp, self.private, str(symlink))
        os.chmod(self.sig, 0o644)
        with self.assertRaises(SignatureError):
            verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)
        os.chmod(self.sig, 0o600)
        with self.assertRaises(OSError):
            verify_signed_checkpoint(self.db, self.cp, self.public, str(symlink))
        with self.assertRaises(FileExistsError):
            generate_keys(self.private, second_sig)

    async def test_short_or_duplicate_or_invalid_signatures_fail_closed(self):
        await self.make_signed()
        original = Path(self.sig).read_bytes()
        for bad in (
            b"{}",
            b'{"format":"duplicate","format":"duplicate"}',
            b"\xff" * 512,
            b"x" * 4097,
            original.replace(b"ed25519-v1", b"unsupported"),
        ):
            Path(self.sig).write_bytes(bad)
            with self.assertRaises((ValueError, UnicodeError, SignatureError)):
                verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)
        Path(self.sig).write_bytes(original)
        proof = verify_signed_checkpoint(self.db, self.cp, self.public, self.sig)
        self.assertTrue(proof["signature_verified"])

    async def test_trusted_signed_checkpoint_rejects_older_online_backup(self):
        created = await self.store.create()
        older = str(self.db_dir / "older.sqlite")
        with sqlite3.connect(self.db) as db, sqlite3.connect(older) as backup:
            db.backup(backup)
        await self.store.execute(
            created["session_id"], created["session_token"],
            "/local.set --name=x --value=7", 0, lambda: {},
        )
        create_checkpoint(self.db, self.cp)
        generate_keys(self.private, self.public)
        sign_checkpoint(self.db, self.cp, self.private, self.sig)
        with sqlite3.connect(older) as db:
            self.assertEqual(verify_audit(db)["events"], 1)
        with self.assertRaises(ValueError):
            verify_signed_checkpoint(older, self.cp, self.public, self.sig)

    async def test_cli_generate_sign_verify_with_explicit_pubkey(self):
        created = await self.store.create()
        create_checkpoint(self.db, self.cp)
        commands = [
            ["keygen", self.private, self.public],
            ["sign", self.db, self.cp, self.private, self.sig],
            ["verify", self.db, self.cp, self.public, self.sig],
        ]
        fingerprints = []
        for args in commands:
            process = subprocess.run(
                [sys.executable, "-m", "gateway.nbos_signed_checkpoint", *args],
                cwd=str(Path(__file__).resolve().parents[1]),
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            payload = json.loads(process.stdout)
            self.assertTrue(payload["ok"])
            fingerprints.append(payload["public_key_sha256"])
            self.assertNotIn(created["session_token"], process.stdout)
            self.assertNotIn(created["session_id"], process.stdout)
            self.assertNotIn(PASSPHRASE, process.stdout)
        self.assertEqual(len(set(fingerprints)), 1)
        failed = subprocess.run(
            [sys.executable, "-m", "gateway.nbos_signed_checkpoint",
             "keygen", self.private, self.public],
            cwd=str(Path(__file__).resolve().parents[1]),
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(failed.returncode, 1)
        self.assertNotIn(self.private, failed.stderr)
        self.assertNotIn(PASSPHRASE, failed.stderr)


if __name__ == "__main__":
    unittest.main()
