"""How a prefix's suggestions are ranked.

The SuggestionService handles caching; the *order* suggestions come back in is
delegated to a Ranker. PopularityRanker sorts by all-time count (the basic
behaviour); TrendingRanker (added next) blends in recent activity. Same /suggest,
same cache -- swap the ranker.
"""

import math
from typing import Protocol

from backend.db.repository import SuggestionRepository
from backend.domain import Suggestion
from backend.recency.base import RecencyStore
from backend.text import normalize_prefix


class Ranker(Protocol):
    def rank(self, prefix: str, limit: int) -> list[Suggestion]:
        """Return up to `limit` suggestions for the already-normalized `prefix`,
        most relevant first."""
        ...


class PopularityRanker(Ranker):
    """Rank purely by all-time count -- the basic behaviour."""

    def __init__(self, repository: SuggestionRepository):
        self._repository = repository

    def rank(self, prefix: str, limit: int) -> list[Suggestion]:
        return self._repository.top_suggestions(prefix, limit)


class TrendingRanker(Ranker):
    """Rank by a blend of all-time count and recent activity (buzz).

    Boost, not dominate: take the top `candidate_pool_size` candidates by count,
    then re-rank *those* by `log(1 + count) + weight * log(1 + buzz)`. Both terms
    are log-dampened, so they share the same scale (~0-10) and `weight` is
    interpretable and traffic-independent -- it says how much a 10x jump in recent
    activity is worth relative to all-time popularity, no matter how large raw
    buzz grows. A query has to be popular enough to enter the pool, so recency
    reorders the popular set rather than letting an unknown query jump the queue.
    """

    def __init__(
        self,
        repository: SuggestionRepository,
        recency_store: RecencyStore,
        weight: float,
        candidate_pool_size: int,
    ):
        self._repository = repository
        self._recency_store = recency_store
        self._weight = weight
        self._candidate_pool_size = candidate_pool_size

    def rank(self, prefix: str, limit: int) -> list[Suggestion]:
        candidates = self._repository.top_suggestions(prefix, self._candidate_pool_size)
        if not candidates:
            return []

        # buzz is keyed by the normalized query, so a candidate's display text is
        # normalized the same way the search path keys it when bumping buzz.
        buzz_keys = [normalize_prefix(candidate.query) for candidate in candidates]
        buzz = self._recency_store.scores(buzz_keys)

        scored = []
        for candidate, key in zip(candidates, buzz_keys):
            score = math.log(1 + candidate.count) + self._weight * math.log(1 + buzz[key])
            scored.append((score, candidate))
        scored.sort(key=lambda pair: pair[0], reverse=True)

        return [candidate for _, candidate in scored[:limit]]

