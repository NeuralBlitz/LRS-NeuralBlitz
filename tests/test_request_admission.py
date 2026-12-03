"""Regression coverage for bounded HTTP admission and lease recovery."""
import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from gateway.request_admission import RequestAdmission


class AdmissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_saturation_preserves_other_service_capacity(self):
        admission = RequestAdmission(total=3, per_service=2)
        with admission.admit("alpha") as first, admission.admit("alpha") as second:
            self.assertTrue(first and second)
            with admission.admit("alpha") as denied:
                self.assertFalse(denied)
            with admission.admit("beta") as admitted:
                self.assertTrue(admitted)
                with admission.admit(None) as full:
                    self.assertFalse(full)
        with admission.admit("alpha") as recovered:
            self.assertTrue(recovered)

    async def test_cancelled_and_failed_work_release_leases(self):
        admission = RequestAdmission(total=1, per_service=1)
        started = asyncio.Event()

        async def work():
            with admission.admit("alpha") as admitted:
                self.assertTrue(admitted)
                started.set()
                await asyncio.Future()

        task = asyncio.create_task(work())
        await started.wait()
        with admission.admit("beta") as denied:
            self.assertFalse(denied)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        with self.assertRaises(RuntimeError):
            with admission.admit("beta") as admitted:
                self.assertTrue(admitted)
                raise RuntimeError("test failure")
        with admission.admit("beta") as recovered:
            self.assertTrue(recovered)
        self.assertEqual(admission._owners, {})
        self.assertEqual(admission._active, 0)

    async def test_parallel_threads_never_exceed_owner_limit(self):
        admission = RequestAdmission(total=8, per_service=4)
        ready = Barrier(12, timeout=5)
        observed = Barrier(12, timeout=5)

        def attempt():
            ready.wait()
            with admission.admit("alpha") as admitted:
                observed.wait()
                return admitted

        with ThreadPoolExecutor(max_workers=12) as executor:
            results = await asyncio.gather(*(
                asyncio.get_running_loop().run_in_executor(executor, attempt)
                for _ in range(12)
            ))
        self.assertEqual(sum(results), 4)
        self.assertEqual(admission._active, 0)
        self.assertEqual(admission._owners, {})

    async def test_legacy_global_limit_and_invalid_configuration(self):
        admission = RequestAdmission(total=2, per_service=1)
        with admission.admit(None) as first, admission.admit(None) as second:
            self.assertTrue(first and second)
            with admission.admit(None) as denied:
                self.assertFalse(denied)
        for total, owner in ((0, 0), (1, 2), (True, 1), (2, -1)):
            with self.subTest(total=total, owner=owner), self.assertRaises(ValueError):
                RequestAdmission(total=total, per_service=owner)
