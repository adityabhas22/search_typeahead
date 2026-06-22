"""The recency ("buzz") store contract.

buzz is a per-query number that goes up when a query is searched and decays over
time, so it measures *recent* activity rather than all-time popularity. The search
path bumps it, a PeriodicWorker decays it, and the trending ranker reads it.

Like the Cache protocol, this is structural -- any class with these four methods
is a RecencyStore -- so an in-memory store and a Redis-backed one are
interchangeable, chosen at the composition root.
"""

from typing import Protocol


class RecencyStore(Protocol):
    def bump(self, query: str, amount: float = 1.0) -> None:
        """Add `amount` of buzz to `query`, creating it if it is new."""
        ...

    def scores(self, queries: list[str]) -> dict[str, float]:
        """Return the current buzz for each query (0.0 if absent).

        Reads many at once because the trending ranker needs the buzz for a whole
        prefix's candidate set in a single round trip.
        """
        ...

    def top(self, n: int) -> list[tuple[str, float]]:
        """Return the `n` highest-buzz queries, highest first -- the leaderboard."""
        ...

    def decay(self) -> None:
        """Multiply all buzz down by the decay factor and drop the negligible
        entries. Called periodically by a PeriodicWorker -- this is the leak."""
        ...
