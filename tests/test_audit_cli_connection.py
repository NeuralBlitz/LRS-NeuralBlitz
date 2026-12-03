import unittest
from unittest.mock import MagicMock, patch
from gateway.nbos_sqlite_audit import main

class AuditCLIConnectionTests(unittest.TestCase):
    def test_connection_closed_on_success_and_failure(self):
        import sqlite3
        for error in (None,sqlite3.OperationalError("test")):
            db=MagicMock()
            with patch("gateway.nbos_sqlite_audit.sys.argv",["audit","/db"]), \
                 patch("gateway.nbos_sqlite_audit.sqlite3.connect",return_value=db), \
                 patch("gateway.nbos_sqlite_audit.verify_audit",return_value={"ok":True},side_effect=error):
                self.assertEqual(main(),int(error is not None))
            db.close.assert_called_once()
