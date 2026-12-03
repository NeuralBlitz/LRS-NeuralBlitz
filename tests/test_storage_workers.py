"""Exercise storage worker capacity across cancellation and failures."""
import asyncio
from contextvars import ContextVar
from threading import Event
import unittest

from gateway.storage_workers import StorageBusy, StorageWorkers


class StorageWorkerTests(unittest.IsolatedAsyncioTestCase):
    async def test_running_cancelled_work_retains_capacity(self):
        workers = StorageWorkers(workers=1, capacity=1)
        started, release, finished = Event(), Event(), Event()

        def operation():
            started.set()
            release.wait(5)
            finished.set()

        task = asyncio.create_task(workers.run(operation))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            with self.assertRaises(StorageBusy):
                await workers.run(lambda: None)
            self.assertFalse(finished.is_set())
        finally:
            release.set()
            await asyncio.to_thread(workers.close)
        self.assertTrue(finished.is_set())

    async def test_abandoned_queue_retains_slot_and_skips_operation(self):
        workers = StorageWorkers(workers=1, capacity=2)
        started, release, executed = Event(), Event(), Event()

        def block():
            started.set()
            release.wait(5)

        first = asyncio.create_task(workers.run(block))
        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 2))
            queued = asyncio.create_task(workers.run(executed.set))
            await asyncio.sleep(0)
            queued.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await queued
            for _ in range(20):
                with self.assertRaises(StorageBusy):
                    await workers.run(executed.set)
            release.set()
            await first
            # Allow the cancelled queued item to be dequeued and release its lease.
            for _ in range(200):
                try:
                    result = await workers.run(lambda: 42)
                    break
                except StorageBusy:
                    await asyncio.sleep(0.005)
            else:
                self.fail("Worker capacity did not recover")
            self.assertEqual(result, 42)
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)
            await asyncio.to_thread(workers.close)
        self.assertFalse(executed.is_set())

    async def test_failure_recovery_context_and_shutdown(self):
        workers = StorageWorkers(workers=1, capacity=1)
        marker = ContextVar("marker", default="missing")
        marker.set("propagated")

        def fail():
            raise ValueError("test failure")

        try:
            self.assertEqual(await workers.run(marker.get), "propagated")
            with self.assertRaisesRegex(ValueError, "test failure"):
                await workers.run(fail)
            self.assertEqual(await workers.run(lambda: 7), 7)
        finally:
            await asyncio.to_thread(workers.close)
        with self.assertRaises(RuntimeError):
            await workers.run(lambda: 8)
        with self.assertRaises(RuntimeError):
            await workers.run(lambda: 9)

    async def test_invalid_limits(self):
        for args in ((0, 1), (2, 1), (True, 2), (1, False)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                StorageWorkers(*args)
