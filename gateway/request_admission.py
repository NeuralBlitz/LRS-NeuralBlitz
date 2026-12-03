"""Bound in-flight authenticated HTTP work per middleware instance."""
from contextlib import contextmanager
from threading import Lock

MAX_IN_FLIGHT = 32
MAX_IN_FLIGHT_PER_SERVICE = 8


class RequestAdmission:
    """Non-queuing, process-local admission; leases end even on cancellation."""

    def __init__(self, total=MAX_IN_FLIGHT, per_service=MAX_IN_FLIGHT_PER_SERVICE):
        if type(total) is not int or type(per_service) is not int or not 1 <= per_service <= total:
            raise ValueError("Invalid HTTP admission limits")
        self._total_limit = total
        self._owner_limit = per_service
        self._active = 0
        self._draining = False
        self._owners: dict[str, int] = {}
        self._lock = Lock()

    def begin_drain(self) -> None:
        with self._lock:
            self._draining = True

    def snapshot(self) -> dict:
        with self._lock:
            return {"active": self._active, "capacity": self._total_limit,
                    "draining": self._draining}

    def _acquire(self, owner: str | None) -> bool:
        with self._lock:
            if self._draining or self._active >= self._total_limit:
                return False
            if owner is not None and self._owners.get(owner, 0) >= self._owner_limit:
                return False
            self._active += 1
            if owner is not None:
                self._owners[owner] = self._owners.get(owner, 0) + 1
            return True

    def _release(self, owner: str | None) -> None:
        with self._lock:
            self._active -= 1
            if owner is not None:
                remaining = self._owners[owner] - 1
                if remaining:
                    self._owners[owner] = remaining
                else:
                    del self._owners[owner]

    @contextmanager
    def admit(self, owner: str | None):
        accepted = self._acquire(owner)
        try:
            yield accepted
        finally:
            if accepted:
                self._release(owner)
