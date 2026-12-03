import asyncio
import unittest
from threading import Event
from gateway.storage_workers import StorageWorkers

class StorageDrainTests(unittest.IsolatedAsyncioTestCase):
    async def test_drain_rejects_new_work_and_tracks_running_lease(self):
        workers = StorageWorkers(1, 2)
        started, release = Event(), Event()
        def operation():
            started.set()
            release.wait(5)
        task = asyncio.create_task(workers.run(operation))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            workers.begin_drain()
            self.assertEqual(workers.snapshot(), {"outstanding": 1, "capacity": 2, "draining": True})
            with self.assertRaisesRegex(RuntimeError, "draining"):
                await workers.run(lambda: None)
        finally:
            release.set()
            await task
            await asyncio.to_thread(workers.close)
        self.assertEqual(workers.snapshot()["outstanding"], 0)
