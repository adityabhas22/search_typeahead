"""A cache node backed by a single Redis instance.

This is a drop-in alternative to InMemoryCache: it implements the same Cache
protocol, so DistributedCache can hold these instead, and the consistent-hash
ring routes keys to one Redis instance per node -- exactly the same routing,
now across separate processes (or containers) and shared between app workers.

Values are JSON-encoded because Redis stores strings. TTL and expiry are handled
by Redis itself (SET ... EX), so there is no lazy expiry to perform here. Hit and
miss counts are kept in this process; the key count comes from Redis (DBSIZE).
"""

import json
from typing import Any

import redis

from backend.cache.base import Cache, CacheStats


class RedisCache(Cache):
    def __init__(self, host: str, port: int):
        # redis.Redis manages a connection pool and is safe to share across the
        # threads FastAPI serves requests on. decode_responses=True returns str
        # (not bytes), so json.loads can read values back directly.
        self._client = redis.Redis(host=host, port=port, decode_responses=True)
        self._hit_count = 0
        self._miss_count = 0

    def get(self, key: str) -> Any | None:
        raw_value = self._client.get(key)
        if raw_value is None:
            self._miss_count += 1
            return None
        self._hit_count += 1
        return json.loads(raw_value)

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        expire_seconds = max(1, int(ttl_seconds))
        self._client.set(key, json.dumps(value), ex=expire_seconds)

    def delete(self, key: str) -> None:
        self._client.delete(key)

    def contains(self, key: str) -> bool:
        return self._client.exists(key) == 1

    def stats(self) -> CacheStats:
        return CacheStats(
            hits=self._hit_count,
            misses=self._miss_count,
            keys=self._client.dbsize(),
        )
