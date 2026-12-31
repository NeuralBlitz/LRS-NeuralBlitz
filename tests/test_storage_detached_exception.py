import asyncio
from threading import Event
import unittest
from gateway.storage_workers import StorageWorkers

class DetachedFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_awaiter_does_not_leave_unhandled_exception(self):
        workers=StorageWorkers(1,1)
        entered,release=Event(),Event()
        loop=asyncio.get_running_loop()
        previous=loop.get_exception_handler()
        errors=[]
        loop.set_exception_handler(lambda loop,context:errors.append(context))
        def fail():
            entered.set()
            release.wait(5)
            raise RuntimeError("detached failure")
        task=asyncio.create_task(workers.run(fail))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait,2))
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            release.set()
            await asyncio.to_thread(workers.close)
            await asyncio.sleep(0)
            self.assertEqual(workers.snapshot()["outstanding"],0)
            self.assertEqual(errors,[])
        finally:
            release.set()
            await asyncio.gather(task,return_exceptions=True)
            await asyncio.to_thread(workers.close)
            loop.set_exception_handler(previous)
