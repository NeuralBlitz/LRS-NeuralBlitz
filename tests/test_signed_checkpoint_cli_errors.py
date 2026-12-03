import contextlib
import io
import sqlite3
import unittest
from unittest.mock import patch
from gateway.nbos_sqlite_audit import AuditIntegrityError
from gateway.nbos_signed_checkpoint import main

class SignedCLIErrorTests(unittest.TestCase):
    def test_database_and_parse_failures_are_sanitized(self):
        for error in (sqlite3.OperationalError("private-path"), AuditIntegrityError("private-path"),
                      RecursionError("private-path")):
            stderr = io.StringIO()
            with patch("gateway.nbos_signed_checkpoint.verify_signed_checkpoint", side_effect=error):
                with contextlib.redirect_stderr(stderr):
                    self.assertEqual(main(["verify", "/db", "/cp", "/key", "/sig"]), 1)
            self.assertNotIn("private-path", stderr.getvalue())
            self.assertIn(type(error).__name__, stderr.getvalue())
