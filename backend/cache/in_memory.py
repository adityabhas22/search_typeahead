"""A single in-memory cache node: a dictionary with per-key expiry.

Each stored entry remembers the moment it expires. Expiry is checked lazily,
when a key is read, so there is no background thread sweeping the cache: a key
that is never read again simply sits in the dictionary until something asks for
it (or the process ends). For a logical demo node that is the right amount of
work -- we can add size-limited eviction later if memory ever becomes a concern.
"""

import time
from typing import Any

from backend.cache.base import Cache, CacheStats


class InMemoryCache(Cache):
    def __init__(self, clock=time.monotonic):
        # The current time is read through `clock`. It defaults to
        # time.monotonic, which always moves forward at a steady rate and is not
        # affected by the system clock being changed. Passing a different clock
        # also lets a test control time directly instead of sleeping.
        self._clock = clock

        # Maps each key to a (expires_at, value) pair.
        self._entry_by_key: dict[str, tuple[float, Any]] = {} #Actual cache storage in memory. 

        self._hit_count = 0
        self._miss_count = 0

    def get(self, key: str) -> Any | None:
        entry = self._entry_by_key.get(key)

        if entry is None:
            self._miss_count += 1
            return None

        expires_at, value = entry

        if self._clock() >= expires_at:
            # The value has expired. Remove it and report a miss.
            del self._entry_by_key[key]
            self._miss_count += 1
            return None

        self._hit_count += 1
        return value

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        expires_at = self._clock() + ttl_seconds
        self._entry_by_key[key] = (expires_at, value)

    def delete(self, key: str) -> None:
        if key in self._entry_by_key:
            del self._entry_by_key[key]

    def contains(self, key: str) -> bool:
        entry = self._entry_by_key.get(key)
        if entry is None:
            return False
        expires_at, _ = entry
        return self._clock() < expires_at

    def stats(self) -> CacheStats:
        return CacheStats(
            hits=self._hit_count,
            misses=self._miss_count,
            keys=len(self._entry_by_key),
        )
