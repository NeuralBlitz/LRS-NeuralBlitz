import unittest
from unittest.mock import patch
from gateway.storage_workers import StorageWorkers

class SubmitFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_submit_failure_reclaims_reserved_capacity(self):
        workers=StorageWorkers(1,1)
        try:
            with patch.object(workers._executor,"submit",side_effect=RuntimeError("injected")):
                with self.assertRaisesRegex(RuntimeError,"injected"):
                    await workers.run(lambda:1)
            self.assertEqual(workers.snapshot()["outstanding"],0)
            self.assertEqual(await workers.run(lambda:2),2)
            self.assertEqual(workers.snapshot()["outstanding"],0)
        finally:
            workers.close()
