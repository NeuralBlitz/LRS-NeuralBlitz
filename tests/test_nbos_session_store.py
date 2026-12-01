"""Real bounded reference session-state transitions, conflicts and expiry."""

import asyncio
import hashlib
import unittest

from gateway.nbcl_subset import SubsetSyntaxError
from gateway.nbos_sessions import (
    MAX_ACTIVE_SESSIONS,
    MIN_TTL_SECONDS,
    MAX_TTL_SECONDS,
    SessionFault,
    SessionStore,
)


class SessionStoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = 1000.0
        self.store = SessionStore(clock=lambda: self.now)
        self.status_calls = 0

    def status(self):
        self.status_calls += 1
        return {"service": "test-only", "verified": False}

    async def test_create_uses_independent_secret_not_stored_in_plaintext(self):
        created = await self.store.create()
        self.assertEqual(created["version"], 0)
        self.assertEqual(created["expires_in_seconds"], MAX_TTL_SECONDS)
        self.assertEqual(len(created["session_id"]), 24)
        self.assertEqual(len(created["session_token"]), 43)
        self.assertEqual(created["max_active_sessions"], MAX_ACTIVE_SESSIONS)
        entry = self.store._sessions[created["session_id"]]
        self.assertNotIn(created["session_token"], repr(entry))
        self.assertEqual(
            entry.secret_digest,
            hashlib.sha256(created["session_token"].encode()).digest(),
        )
        detail = await self.store.inspect(
            created["session_id"], created["session_token"]
        )
        self.assertEqual(detail["registers"], {})
        self.assertNotIn("session_token", detail)

    async def test_local_state_persists_only_for_authorized_live_session(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        first = await self.store.execute(
            sid, token, "/local.set --name=count --value=12", 0, self.status
        )
        self.assertEqual(first["version"], 1)
        self.assertEqual(first["final_locals"], {"count": 12})
        second = await self.store.execute(
            sid, token, "/local.add --name=count --value=7\n/local.get --name=count",
            1, self.status
        )
        self.assertEqual(second["version"], 2)
        self.assertEqual(second["steps"][-1]["result"]["value"], 19)
        detail = await self.store.inspect(sid, token)
        self.assertEqual(detail["registers"], {"count": 19})
        self.assertEqual(detail["version"], 2)
        # This store does not change the stateless interpreter default.
        from gateway.nbcl_subset import run_program
        with self.assertRaises(SubsetSyntaxError):
            run_program("/local.get --name=count", self.status)

    async def test_wrong_or_missing_secret_does_not_expose_or_modify_session(self):
        created = await self.store.create()
        sid, secret = created["session_id"], created["session_token"]
        for wrong in ("", "x" * 43, None, "a" * 1000):
            with self.subTest(secret=repr(wrong)[:12]):
                with self.assertRaises(SessionFault) as caught:
                    await self.store.inspect(sid, wrong)
                self.assertEqual(caught.exception.status, 404)
                self.assertEqual(caught.exception.code, "session_unavailable")
                with self.assertRaises(SessionFault):
                    await self.store.execute(
                        sid, wrong, "/local.set --name=x --value=5", 0, self.status
                    )
                with self.assertRaises(SessionFault):
                    await self.store.revoke(sid, wrong)
        self.assertEqual((await self.store.inspect(sid, secret))["registers"], {})

    async def test_version_conflict_prevents_replay_and_commit(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(sid, token, "/local.set --name=x --value=1", 0, self.status)
        with self.assertRaises(SessionFault) as caught:
            await self.store.execute(
                sid, token, "/local.add --name=x --value=100", 0, self.status
            )
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(caught.exception.code, "session_version_conflict")
        self.assertEqual((await self.store.inspect(sid, token))["registers"], {"x": 1})

    async def test_concurrent_writers_with_one_expected_version_have_one_winner(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        async def write(value):
            try:
                return await self.store.execute(
                    sid, token, f"/local.set --name=x --value={value}",
                    0, self.status,
                )
            except SessionFault as exc:
                return exc
        outcomes = await asyncio.gather(write(3), write(17))
        winners = [r for r in outcomes if isinstance(r, dict)]
        conflicts = [r for r in outcomes if isinstance(r, SessionFault)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].status, 409)
        self.assertEqual((await self.store.inspect(sid, token))["version"], 1)
        self.assertIn(
            (await self.store.inspect(sid, token))["registers"]["x"], (3, 17)
        )

    async def test_invalid_program_causes_no_partial_state_or_provider_calls(self):
        created = await self.store.create()
        sid, token = created["session_id"], created["session_token"]
        await self.store.execute(sid, token, "/local.set --name=x --value=1000000", 0, self.status)
        with self.assertRaises(SubsetSyntaxError):
            await self.store.execute(
                sid, token, "/status\n/local.add --name=x --value=1", 1, self.status
            )
        self.assertEqual(self.status_calls, 0)
        current = await self.store.inspect(sid, token)
        self.assertEqual(current["registers"], {"x": 1000000})
        self.assertEqual(current["version"], 1)
        await self.store.execute(sid, token, "/local.set --name=x --value=-3", 1, self.status)

    async def test_absolute_expiration_revocation_and_no_renewal(self):
        created = await self.store.create(MIN_TTL_SECONDS)
        sid, token = created["session_id"], created["session_token"]
        self.now += MIN_TTL_SECONDS - 0.5
        self.assertEqual(
            (await self.store.inspect(sid, token))["expires_in_seconds"], 1
        )
        self.now += 0.5
        with self.assertRaises(SessionFault) as caught:
            await self.store.inspect(sid, token)
        self.assertEqual(caught.exception.status, 404)
        self.assertNotIn(sid, self.store._sessions)
        another = await self.store.create()
        await self.store.revoke(another["session_id"], another["session_token"])
        with self.assertRaises(SessionFault):
            await self.store.inspect(another["session_id"], another["session_token"])

    async def test_limits_and_prune_unblock_capacity(self):
        for value in (None, True, 29, 901, -1, 30.0, "900"):
            with self.subTest(ttl=value):
                with self.assertRaises(SessionFault) as caught:
                    await self.store.create(value)
                self.assertEqual(caught.exception.status, 422)
        for _ in range(MAX_ACTIVE_SESSIONS):
            await self.store.create(MIN_TTL_SECONDS)
        with self.assertRaises(SessionFault) as full:
            await self.store.create()
        self.assertEqual(full.exception.status, 429)
        self.now += MIN_TTL_SECONDS
        recovered = await self.store.create()
        self.assertEqual(len(self.store._sessions), 1)
        self.assertEqual(recovered["version"], 0)

    async def test_new_session_cannot_read_another_sessions_registers(self):
        a, b = await self.store.create(), await self.store.create()
        await self.store.execute(
            a["session_id"], a["session_token"], "/local.set --name=x --value=777",
            0, self.status
        )
        with self.assertRaises(SubsetSyntaxError):
            await self.store.execute(
                b["session_id"], b["session_token"], "/local.get --name=x",
                0, self.status
            )
        self.assertEqual(
            (await self.store.inspect(b["session_id"], b["session_token"]))["registers"],
            {},
        )


if __name__ == "__main__":
    unittest.main()
