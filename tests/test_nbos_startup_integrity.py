"""Regression tests for opt-in reference startup integrity."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gateway.nbos_startup_integrity import (
    SQLITE_PATH, CHECKPOINT, PUBLIC_KEY, SIGNATURE, verify_startup_integrity,
)


class StartupIntegrityTests(unittest.TestCase):
    def test_unconfigured_mode_is_backward_compatible(self):
        self.assertFalse(verify_startup_integrity({}))
        self.assertFalse(verify_startup_integrity({SQLITE_PATH: "/unused"}))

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
