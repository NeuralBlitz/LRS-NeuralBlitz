"""Verify storage admission and cancellation through SQLite session transactions."""
import asyncio
from contextlib import closing
import os
from pathlib import Path
import sqlite3
from threading import Event
import tempfile
import unittest
from unittest.mock import patch

from gateway.nbos_sessions import SessionFault
from gateway.nbos_sqlite_audit import verify_audit
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.storage_workers import StorageWorkers


@unittest.skipUnless(hasattr(os, "getuid"), "POSIX custody required")
class SQLiteWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_transaction_holds_capacity_until_commit(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "sessions.sqlite")
            store = SQLiteSessionStore(path)
            record = await store.create(owner="alpha")
            sid, secret = record["session_id"], record["session_token"]
            workers = StorageWorkers(workers=1, capacity=1)
            started, release = Event(), Event()

            def status():
                started.set()
                if not release.wait(5):
                    raise RuntimeError("test release timed out")
                return {"ok": True}

            with patch("gateway.nbos_sqlite_sessions.SQLITE_WORKERS", workers):
                task = asyncio.create_task(
                    store.execute(sid, secret, "/status", 0, status, owner="alpha")
                )
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    with self.assertRaises(SessionFault) as busy:
                        await store.create(owner="beta")
                    self.assertEqual((busy.exception.status, busy.exception.code),
                                     (503, "reference_storage_busy"))
                finally:
                    release.set()
                    await asyncio.gather(task, return_exceptions=True)
                    await asyncio.to_thread(workers.close)
            # Cancellation cannot undo work that already entered its transaction.
            self.assertEqual((await store.inspect(sid, secret, owner="alpha"))["version"], 1)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(verify_audit(db)["events"], 2)
                self.assertEqual(db.execute("SELECT count(*) FROM reference_sessions").fetchone()[0], 1)

    async def test_sqlite_busy_is_classified_without_hiding_other_errors(self):
        for error_code, mapped in ((sqlite3.SQLITE_BUSY, True), (sqlite3.SQLITE_ERROR, False)):
            error = sqlite3.OperationalError("test detail")
            error.sqlite_errorcode = error_code

            def fail():
                raise error

            if mapped:
                with self.assertRaises(SessionFault) as caught:
                    await SQLiteSessionStore._dispatch(fail)
                self.assertEqual((caught.exception.status, caught.exception.code),
                                 (503, "reference_storage_busy"))
            else:
                with self.assertRaises(sqlite3.OperationalError):
                    await SQLiteSessionStore._dispatch(fail)
