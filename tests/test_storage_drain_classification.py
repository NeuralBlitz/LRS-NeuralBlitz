import unittest
from gateway.storage_workers import StorageWorkers, StorageBusy
from gateway.nbos_sqlite_sessions import SQLiteSessionStore
from gateway.nbos_sessions import SessionFault
from unittest.mock import patch

class DrainClassificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_drain_maps_to_busy_response(self):
        workers=StorageWorkers(1,1)
        try:
            workers.begin_drain()
            with self.assertRaises(StorageBusy):
                await workers.run(lambda:None)
            with patch("gateway.nbos_sqlite_sessions.SQLITE_WORKERS",workers):
                with self.assertRaises(SessionFault) as fault:
                    await SQLiteSessionStore._dispatch(lambda:None)
            self.assertEqual((fault.exception.status,fault.exception.code),(503,"reference_storage_busy"))
        finally:
            workers.close()
