import asyncio
import unittest
from threading import Event
from gateway.drain import drain
from gateway.request_admission import RequestAdmission
from gateway.storage_workers import StorageWorkers, StorageBusy

class DrainCoordinationTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_timeout_does_not_close_storage_early(self):
        admission=RequestAdmission(total=1,per_service=1)
        storage=StorageWorkers(1,1)
        try:
            with admission.admit("alpha") as accepted:
                self.assertTrue(accepted)
                self.assertFalse(await drain(admission,storage,timeout=0.01,interval=0.005))
                self.assertFalse(storage.snapshot()["draining"])
                self.assertEqual(await storage.run(lambda:7),7)
            self.assertTrue(await drain(admission,storage))
            self.assertTrue(storage.snapshot()["draining"])
        finally:
            storage.close()

    async def test_running_storage_work_outlives_drain_timeout(self):
        admission=RequestAdmission()
        storage=StorageWorkers(1,1)
        entered,release=Event(),Event()
        def work():
            entered.set()
            release.wait(3)
        task=asyncio.create_task(storage.run(work))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait,2))
            self.assertFalse(await drain(admission,storage,timeout=0.01,interval=0.005))
            self.assertEqual(storage.snapshot()["outstanding"],1)
            release.set()
            await task
            self.assertTrue(await drain(admission,storage))
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
            await asyncio.to_thread(storage.close)
