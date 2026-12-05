"""Process-local bounded SQLite worker dispatch.

Cancellation of an awaiter does not cancel a running transaction or release
its capacity. Capacity follows the underlying concurrent future.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import BoundedSemaphore, Event, Lock


class StorageBusy(RuntimeError):
    """No capacity available for another storage operation."""


class StorageWorkers:
    def __init__(self, workers=4, capacity=32):
        if type(workers) is not int or type(capacity) is not int or not 1 <= workers <= capacity:
            raise ValueError("Invalid storage worker limits")
        self._slots = BoundedSemaphore(capacity)
        self._state_lock = Lock()
        self._outstanding = 0
        self._capacity = capacity
        self._draining = False
        self._executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="nbos-db")

    def begin_drain(self):
        with self._state_lock:
            self._draining = True

    def snapshot(self):
        with self._state_lock:
            return {"outstanding": self._outstanding, "capacity": self._capacity,
                    "draining": self._draining}

    def _release(self):
        with self._state_lock:
            self._outstanding -= 1
            self._slots.release()

    async def run(self, operation, *args):
        abandoned = Event()
        context = copy_context()

        def work():
            # Keep the lease until dequeue, even for abandoned queued work.
            # Cancelling the concurrent future early would permit an unbounded
            # backlog of cancelled work items in the executor queue.
            if not abandoned.is_set():
                return context.run(operation, *args)
            return None

        with self._state_lock:
            if self._draining:
                raise StorageBusy("Reference storage workers are draining")
            if not self._slots.acquire(blocking=False):
                raise StorageBusy("Reference storage capacity exceeded")
            self._outstanding += 1
            try:
                future = self._executor.submit(work)
            except BaseException:
                self._outstanding -= 1
                self._slots.release()
                raise
        future.add_done_callback(lambda _: self._release())
        wrapped = asyncio.wrap_future(future)
        # Consume an eventual error even when the HTTP awaiter was cancelled.
        wrapped.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        try:
            return await asyncio.shield(wrapped)
        except asyncio.CancelledError:
            # Skip abandoned queued work at dequeue; already running work
            # retains its lease through completion and may still commit.
            abandoned.set()
            raise

    def close(self):
        """Wait for submitted work; intended for tests and quiesced shutdown."""
        self.begin_drain()
        self._executor.shutdown(wait=True, cancel_futures=True)


# Shared across stores in one interpreter; threads are created lazily.
SQLITE_WORKERS = StorageWorkers()
