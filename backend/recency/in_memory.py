"""An in-process recency store: a dict of query -> buzz.

Used for tests and for running trending without Redis. The Redis-backed store
mirrors this behaviour with a sorted set.

`decay_factor` is the per-tick multiplier (0 < f < 1): every decay() multiplies
each buzz by it, and anything that falls below `min_score` is dropped (it has
leaked to ~0, so the query is no longer trending and we evict it to bound memory).

A lock guards the dict because bump() runs on request threads while decay() runs
on the decay worker thread -- without it their read-modify-writes would race and
lose buzz updates.
"""

import threading

from backend.recency.base import RecencyStore


class InMemoryRecencyStore(RecencyStore):
    def __init__(self, decay_factor: float, min_score: float = 0.01):
        self._decay_factor = decay_factor
        self._min_score = min_score
        self._buzz: dict[str, float] = {}
        self._lock = threading.Lock()

    def bump(self, query: str, amount: float = 1.0) -> None:
        with self._lock:
            self._buzz[query] = self._buzz.get(query, 0.0) + amount

    def scores(self, queries: list[str]) -> dict[str, float]:
        with self._lock:
            return {query: self._buzz.get(query, 0.0) for query in queries}

    def top(self, n: int) -> list[tuple[str, float]]:
        with self._lock:
            ranked = sorted(self._buzz.items(), key=lambda item: item[1], reverse=True)
        return ranked[:n]

    def decay(self) -> None:
        with self._lock:
            for query in list(self._buzz.keys()):
                decayed = self._buzz[query] * self._decay_factor
                if decayed < self._min_score:
                    del self._buzz[query]
                else:
                    self._buzz[query] = decayed
