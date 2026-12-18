"""Cooperative drain of local HTTP admission and storage workers."""
import asyncio
import math
import time


async def drain(admission, storage, *, timeout=30.0, interval=0.05):
    """Return True only when both local budgets have drained.

    Accepted HTTP work may submit storage operations until HTTP drains.
    Timeout deliberately leaves the initiated drain in place.
    This does not stop public routes, threads, processes or the server.
    """
    for value in (timeout, interval):
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError("Positive finite drain timing required")
    deadline = time.monotonic() + timeout
    admission.begin_drain()

    async def wait_for_zero(snapshot, key):
        while True:
            if snapshot()[key] == 0:
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(interval, remaining))

    if not await wait_for_zero(admission.snapshot, "active"):
        return False
    storage.begin_drain()
    return await wait_for_zero(storage.snapshot, "outstanding")
