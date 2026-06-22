"""Consistent hashing: decide which cache node owns a given key.

A plain `hash(key) % number_of_nodes` looks simpler, but when you add or remove
a node `number_of_nodes` changes, and almost every key suddenly maps to a
different node -- the whole cache effectively empties at once.

Consistent hashing avoids that. Every node is placed at many points around a
fixed circle ("the ring"). To find a key's node, we hash the key to a point on
the same circle and walk clockwise to the first node we meet. Adding or removing
a node only changes the keys that sat between that node and its neighbour --
roughly 1/N of them -- instead of all of them.

Placing each node at many points ("virtual nodes") keeps the load even: with
only one point per node, five nodes would carve the circle into five uneven arcs
and some nodes would get far more keys than others.
"""

import hashlib
from bisect import bisect

DEFAULT_VIRTUAL_NODES_PER_NODE = 150


class ConsistentHashRing:
    def __init__(
        self,
        node_ids: list[str],
        virtual_nodes_per_node: int = DEFAULT_VIRTUAL_NODES_PER_NODE,
    ):
        self._virtual_nodes_per_node = virtual_nodes_per_node

        # Which node owns each point on the ring.
        self._node_id_by_point: dict[int, str] = {}

        # Every point from the dict above, kept in sorted order so we can
        # binary-search for the next point clockwise from a key.
        self._sorted_points: list[int] = []

        for node_id in node_ids:
            self.add_node(node_id)

    def add_node(self, node_id: str) -> None:
        """Place a node at `virtual_nodes_per_node` points around the ring."""
        for replica_index in range(self._virtual_nodes_per_node):
            virtual_node_name = f"{node_id}#{replica_index}"
            point = self._hash(virtual_node_name)
            self._node_id_by_point[point] = node_id
        self._rebuild_sorted_points()

    def remove_node(self, node_id: str) -> None:
        """Remove every point that belongs to `node_id`."""
        for replica_index in range(self._virtual_nodes_per_node):
            virtual_node_name = f"{node_id}#{replica_index}"
            point = self._hash(virtual_node_name)
            if point in self._node_id_by_point:
                del self._node_id_by_point[point]
        self._rebuild_sorted_points()

    def get_node(self, key: str) -> str:
        """Return the id of the node that owns `key`."""
        if not self._sorted_points:
            raise LookupError("The ring has no nodes.")

        key_point = self._hash(key)

        # Find the first ring point that sits clockwise from the key.
        index = bisect(self._sorted_points, key_point)

        # If the key is past the last point, wrap around to the first one.
        if index == len(self._sorted_points):
            index = 0

        owning_point = self._sorted_points[index]
        return self._node_id_by_point[owning_point]

    def _hash(self, value: str) -> int:
        """Hash a string to a stable point on the ring (a large integer).

        We use sha1 rather than Python's built-in hash() because hash() is
        randomised per process: it would move every key to a different node each
        time the program restarts, which makes the cache and /cache/debug behave
        differently on every run.
        """
        digest = hashlib.sha1(value.encode("utf-8")).digest()
        first_eight_bytes = digest[:8] #First 8 bytes of the digest
        return int.from_bytes(first_eight_bytes, "big") #Convert the first 8 bytes to an integer

    def _rebuild_sorted_points(self) -> None:
        self._sorted_points = sorted(self._node_id_by_point.keys())
