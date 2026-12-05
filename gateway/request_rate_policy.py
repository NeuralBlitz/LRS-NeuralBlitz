"""Process-local rate policy primitive; not wired into the gateway."""
from dataclasses import dataclass
import math
from threading import Lock
import time


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RequestRatePolicy:
    def __init__(self, *, global_rate=32.0, global_burst=32,
                 owner_rate=8.0, owner_burst=8, max_owners=64, clock=time.monotonic):
        for value in (global_rate, owner_rate):
            if type(value) not in (int,float) or not math.isfinite(value) or value <= 0:
                raise ValueError("Positive finite rate required")
        for value in (global_burst, owner_burst, max_owners):
            if type(value) is not int or value < 1:
                raise ValueError("Positive integer capacity required")
        self._global_rate,self._global_burst=global_rate,global_burst
        self._owner_rate,self._owner_burst=owner_rate,owner_burst
        self._max_owners=max_owners
        self._clock=clock
        self._lock=Lock()
        now=clock()
        if not math.isfinite(now):
            raise ValueError("Invalid rate-policy clock")
        self._global=_Bucket(float(global_burst),now)
        self._owners={}

    @staticmethod
    def _refill(bucket,now,rate,burst):
        elapsed=max(0.0,now-bucket.updated)
        bucket.tokens=min(float(burst),bucket.tokens+elapsed*rate)
        bucket.updated=max(now,bucket.updated)

    def allow(self, owner=None):
        with self._lock:
            now=self._clock()
            if not math.isfinite(now):
                raise ValueError("Invalid rate-policy clock")
            self._refill(self._global,now,self._global_rate,self._global_burst)
            if self._global.tokens < 1:
                return False
            if owner is not None:
                if owner not in self._owners:
                    for key,bucket in list(self._owners.items()):
                        # A fully refilled idle bucket can be safely retired.
                        if now-bucket.updated >= self._owner_burst/self._owner_rate:
                            del self._owners[key]
                    if len(self._owners) >= self._max_owners:
                        return False
                    self._owners[owner]=_Bucket(float(self._owner_burst),now)
                bucket=self._owners[owner]
                self._refill(bucket,now,self._owner_rate,self._owner_burst)
                if bucket.tokens < 1:
                    return False
                bucket.tokens-=1
            self._global.tokens-=1
            return True
