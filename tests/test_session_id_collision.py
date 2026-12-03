import unittest
from unittest.mock import patch
from gateway.nbos_sessions import SessionStore, SessionFault

class CollisionTests(unittest.IsolatedAsyncioTestCase):
    async def test_existing_session_survives_collision(self):
        store=SessionStore()
        with patch("gateway.nbos_sessions.secrets.token_urlsafe",side_effect=["a"*24,"b"*43,"a"*24]):
            first=await store.create()
            with self.assertRaises(SessionFault) as failure:
                await store.create()
            self.assertEqual(failure.exception.status,503)
        self.assertEqual((await store.inspect(first["session_id"],first["session_token"]))["version"],0)
