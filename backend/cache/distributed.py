"""A cache made of several smaller caches, with a consistent-hash ring deciding
which one owns each key.

Each backing cache is simply a `Cache` -- today an InMemoryCache, later a
RedisCache, or a mix of the two. DistributedCache does not care which kind it
holds: it only calls the four Cache methods on whichever node the ring selects.
That is what lets the same class model "several in-memory nodes in one process"
now and "several real Redis instances" later, by changing only what is passed
into the constructor.

DistributedCache is itself a Cache, so callers cannot tell whether they are
talking to one node or many. The single extra method, node_for(), exists only so
the /cache/debug endpoint can report which node owns a prefix.
"""

from typing import Any

from backend.cache.base import Cache, CacheStats
from backend.cache.consistent_hashing import (
    DEFAULT_VIRTUAL_NODES_PER_NODE,
    ConsistentHashRing,
)


class DistributedCache(Cache):
    def __init__(
        self,
        nodes: dict[str, Cache],
        virtual_nodes_per_node: int = DEFAULT_VIRTUAL_NODES_PER_NODE,
    ):
        # Maps a node id to the cache that stores that node's data. The node ids
        # (the dictionary keys) are the names that get placed on the ring.
        self._cache_by_node_id = nodes

        node_ids = list(nodes.keys())
        self._ring = ConsistentHashRing(node_ids, virtual_nodes_per_node)

    def get(self, key: str) -> Any | None:
        node = self._node_for_key(key)
        return node.get(key)

    def set(self, key: str, value: Any, ttl_seconds: float) -> None:
        node = self._node_for_key(key)
        node.set(key, value, ttl_seconds)

    def delete(self, key: str) -> None:
        node = self._node_for_key(key)
        node.delete(key)

    def contains(self, key: str) -> bool:
        node = self._node_for_key(key)
        return node.contains(key)

    def node_for(self, key: str) -> str:
        """Return the id of the node that owns `key` (used by /cache/debug)."""
        return self._ring.get_node(key)

    def stats(self) -> CacheStats:
        """Combine every node's stats into one cluster-wide snapshot."""
        total_hits = 0
        total_misses = 0
        total_keys = 0
        for node in self._cache_by_node_id.values():
            node_stats = node.stats()
            total_hits += node_stats.hits
            total_misses += node_stats.misses
            total_keys += node_stats.keys
        return CacheStats(hits=total_hits, misses=total_misses, keys=total_keys)

    def stats_by_node(self) -> dict[str, CacheStats]:
        """Return each node's stats separately, keyed by node id.

        Useful for showing how evenly the ring spread the load across nodes.
        """
        stats_by_node_id = {}
        for node_id, node in self._cache_by_node_id.items():
            stats_by_node_id[node_id] = node.stats()
        return stats_by_node_id

    def _node_for_key(self, key: str) -> Cache:
        node_id = self._ring.get_node(key)
        return self._cache_by_node_id[node_id]
