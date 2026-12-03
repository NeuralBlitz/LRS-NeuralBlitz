import unittest
from gateway.nbos_sessions import SessionStore

class SessionClockTests(unittest.IsolatedAsyncioTestCase):
    async def test_nonfinite_clock_rejects_creation_without_state(self):
        for value in (float("nan"),float("inf"),float("-inf")):
            store=SessionStore(clock=lambda:value)
            with self.assertRaisesRegex(RuntimeError,"clock"):
                await store.create()
            self.assertEqual(store._sessions,{})
