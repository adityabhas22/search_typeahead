"""The cache contract that the rest of the system depends on.

`Cache` is a Protocol: any class that has these four methods *is* a Cache, with
no need to inherit from anything. Services depend on this protocol rather than on
a concrete cache, so we can swap a single in-memory node for a distributed
cluster (or a Redis-backed node later) without changing any calling code.

A cache value may be any JSON-serialisable object. In this project it is the list
of suggestion dictionaries for a prefix. Keeping values JSON-serialisable is a
deliberate choice: it means a Redis-backed node can store the exact same values
later without changing how callers use the cache.
"""

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class CacheStats:
    """A point-in-time snapshot of how a cache is performing."""

    hits: int  # reads that found a live value
    misses: int  # reads that found nothing, or found an expired value
    keys: int  # how many values are currently stored

    @property
    def hit_rate(self) -> float:
        """The fraction of reads that were hits, from 0.0 to 1.0."""
        total_reads = self.hits + self.misses
        if total_reads == 0:
            return 0.0
        return self.hits / total_reads


class Cache(Protocol):
    def get(self, key: str) -> Any | None:
        """Return the stored value for `key`, or None if it is missing or expired."""
        ...

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        """Store `value` under `key`, replacing any value already there.

        The value should be treated as missing once `ttl_seconds` have passed.
        """
        ...

    def delete(self, key: str) -> None:
        """Remove `key` if it is present. Deleting a missing key is not an error."""
        ...

    def contains(self, key: str) -> bool:
        """Whether a live (unexpired) value exists for `key`.

        Unlike get(), this does NOT record a hit or miss -- it is for inspection
        (e.g. /cache/debug) so checking the cache cannot distort its stats.
        """
        ...

    def stats(self) -> CacheStats:
        """Return a snapshot of the hit and miss counts and the current size."""
        ...
