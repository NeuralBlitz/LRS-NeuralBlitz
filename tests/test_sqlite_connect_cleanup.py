import sqlite3
import unittest
from unittest.mock import Mock, patch
from gateway.nbos_sqlite_sessions import SQLiteSessionStore

class ConnectCleanupTests(unittest.TestCase):
    def test_failed_configuration_closes_handle(self):
        store=object.__new__(SQLiteSessionStore)
        store.path="/unused"
        connection=Mock()
        connection.execute.side_effect=sqlite3.OperationalError("test failure")
        with patch("gateway.nbos_sqlite_sessions.sqlite3.connect",return_value=connection):
            with self.assertRaises(sqlite3.OperationalError):
                store._connect()
        connection.close.assert_called_once()
