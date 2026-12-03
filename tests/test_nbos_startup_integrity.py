"""Regression tests for opt-in reference startup integrity."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gateway.nbos_startup_integrity import (
    SQLITE_PATH, CHECKPOINT, PUBLIC_KEY, SIGNATURE, REQUIRED, verify_startup_integrity,
)


class StartupIntegrityTests(unittest.TestCase):
    def test_unconfigured_mode_is_backward_compatible(self):
        self.assertFalse(verify_startup_integrity({}))
        self.assertFalse(verify_startup_integrity({SQLITE_PATH: "/unused"}))

    def test_required_mode_cannot_silently_downgrade(self):
        for value in ("1", "", "true", "invalid"):
            with self.subTest(value=value), self.assertRaisesRegex(
                RuntimeError, "^NBOS startup integrity verification failed$"
            ):
                verify_startup_integrity({REQUIRED: value})
        self.assertFalse(verify_startup_integrity({REQUIRED: "0"}))
        with self.assertRaises(RuntimeError):
            verify_startup_integrity({REQUIRED: "0", CHECKPOINT: "/partial"})

    def test_partial_configuration_fails_closed(self):
        for name in (CHECKPOINT, PUBLIC_KEY, SIGNATURE):
            with self.subTest(name=name), self.assertRaisesRegex(
                RuntimeError, "^NBOS startup integrity verification failed$"
            ):
                verify_startup_integrity({name: ""})

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
    def test_missing_database_is_not_created(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "missing.sqlite"
            env = {SQLITE_PATH: str(db), CHECKPOINT: "/unused-checkpoint",
                   PUBLIC_KEY: "/unused-key", SIGNATURE: "/unused-signature"}
            with self.assertRaisesRegex(RuntimeError, "startup integrity"):
                verify_startup_integrity(env)
            self.assertFalse(db.exists())

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
    def test_database_aliases_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "state.sqlite"
            db.touch(mode=0o600)
            alias = Path(directory) / "alias.sqlite"
            env = {REQUIRED: "1", SQLITE_PATH: str(db),
                   CHECKPOINT: "/unused-checkpoint", PUBLIC_KEY: "/unused-key",
                   SIGNATURE: "/unused-signature"}
            alias.symlink_to(db)
            with self.assertRaisesRegex(RuntimeError, "startup integrity"):
                verify_startup_integrity({**env, SQLITE_PATH: str(alias)})
            alias.unlink()
            os.link(db, alias)
            with self.assertRaisesRegex(RuntimeError, "startup integrity"):
                verify_startup_integrity(env)

    @unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
    def test_verifier_result_and_sanitized_failures(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "state.sqlite"
            db.touch(mode=0o600)
            env = {SQLITE_PATH: str(db), CHECKPOINT: "/unused-checkpoint",
                   PUBLIC_KEY: "/unused-key", SIGNATURE: "/unused-signature"}
            target = "gateway.nbos_signed_checkpoint.verify_signed_checkpoint"
            with patch(target, return_value={"ok": True, "signature_verified": True}) as verifier:
                self.assertTrue(verify_startup_integrity(env))
                verifier.assert_called_once_with(str(db), "/unused-checkpoint",
                                                 "/unused-key", "/unused-signature")
            with patch(target, return_value={"ok": True}):
                with self.assertRaisesRegex(RuntimeError, "startup integrity"):
                    verify_startup_integrity(env)
            with patch(target, side_effect=ValueError("sensitive internal detail")):
                with self.assertRaises(RuntimeError) as caught:
                    verify_startup_integrity(env)
                self.assertEqual(str(caught.exception),
                                 "NBOS startup integrity verification failed")
            db.chmod(0o644)
            with patch(target) as verifier:
                with self.assertRaises(RuntimeError):
                    verify_startup_integrity(env)
                verifier.assert_not_called()


@unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
class StartupIntegrityIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_signed_checkpoint_and_rollback(self):
        import sqlite3
        import subprocess
        import sys
        from contextlib import closing
        from gateway.nbos_sqlite_sessions import SQLiteSessionStore
        from gateway.nbos_sqlite_checkpoint import create_checkpoint
        from gateway.nbos_signed_checkpoint import generate_keys, sign_checkpoint

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state, trust = root / "state", root / "trust"
            state.mkdir(mode=0o700)
            trust.mkdir(mode=0o700)
            db, old = state / "current.sqlite", state / "old.sqlite"
            checkpoint, signature = trust / "checkpoint.json", trust / "signature.json"
            private, public = trust / "private.pem", trust / "public.pem"
            store = SQLiteSessionStore(str(db))
            await store.create(120)
            with closing(sqlite3.connect(db)) as source:
                with closing(sqlite3.connect(old)) as target:
                    source.backup(target)
            old.chmod(0o600)
            await store.create(120)
            create_checkpoint(str(db), str(checkpoint))
            with patch.dict(os.environ, {
                "LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE": "test-only-startup-integrity-passphrase"
            }):
                generate_keys(str(private), str(public))
                sign_checkpoint(str(db), str(checkpoint), str(private), str(signature))
            env = {REQUIRED: "1", SQLITE_PATH: str(db), CHECKPOINT: str(checkpoint),
                   PUBLIC_KEY: str(public), SIGNATURE: str(signature)}
            self.assertTrue(verify_startup_integrity(env))
            await store.create(120)
            self.assertTrue(verify_startup_integrity(env))

            # Exercise the actual reference module import in a separate process.
            child_env = {**os.environ, **env}
            child_env.pop("LRS_NBOS_CHECKPOINT_KEY_PASSPHRASE", None)
            command = [sys.executable, "-c",
                       "from gateway.nbos_reference import app; "
                       "assert app.state.startup_integrity_verified is True"]
            accepted = subprocess.run(command, env=child_env, capture_output=True,
                                      text=True, timeout=15)
            self.assertEqual(accepted.returncode, 0, accepted.stderr)
            rolled_back = {**env, SQLITE_PATH: str(old)}
            with self.assertRaisesRegex(RuntimeError, "startup integrity"):
                verify_startup_integrity(rolled_back)
            rejected = subprocess.run(command, env={**child_env, **rolled_back},
                                      capture_output=True, text=True, timeout=15)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("NBOS startup integrity verification failed", rejected.stderr)
            self.assertNotIn(str(old), rejected.stderr)
