"""The suggestion service: the read path behind GET /suggest, plus startup warming.

It follows the cache-aside pattern. Try the cache first; on a miss, ask the
repository and store the result so the next request for that prefix is a hit. A
miss is an ordinary event -- cached entries expire, and the long tail of rare
prefixes is never all cached at once -- so the fallback to the database is part
of normal operation, not an error path.

The cache always stores the canonical top MAX_SUGGESTIONS for a prefix, and a
request's `limit` is applied as a slice when reading. That way one cached entry
serves any limit up to the maximum, and warming and requests can never disagree
about how many results an entry holds.

At startup the cache is warmed with the prefixes that lead to the most popular
queries (see popular_prefixes + warm), so the first requests after boot are cache
hits rather than cold database reads.

The service depends only on the Cache and Ranker protocols, so it cannot tell
whether the cache is one node or a distributed cluster, nor how suggestions are
ranked.
"""

import time
from dataclasses import asdict, dataclass

from backend.cache.base import Cache
from backend.db.repository import SuggestionRepository
from backend.domain import Suggestion
from backend.services.ranker import Ranker
from backend.text import normalize_prefix

DEFAULT_TTL_SECONDS = 30.0

# The most suggestions we ever cache or return for a prefix. The assignment caps
# a response at 10, so the cache holds 10 and requests slice down from there.
MAX_SUGGESTIONS = 10


@dataclass(frozen=True)
class WarmReport:
    """The outcome of a warming pass, for logging at startup."""

    requested_prefixes: int
    warmed_prefixes: int
    duration_seconds: float


def suggestion_cache_key(namespace: str, normalized_prefix: str) -> str:
    """The cache key under which a prefix's suggestion list is stored.

    The namespace (e.g. "popularity" or "trending") keeps the two ranking caches
    from colliding on the same prefix. Defined in one place so the service (which
    stores entries) and /cache/debug (which inspects them) always agree. Expects
    an already-normalized prefix.
    """
    return f"suggest:{namespace}:{normalized_prefix}"


def prefixes_from_queries(queries: list[str], max_prefix_length: int) -> list[str]:
    """Return the distinct prefixes (up to max_prefix_length) of the given queries.

    A query like "google" with max_prefix_length=4 yields "g", "go", "goo",
    "goog" -- the partial strings a user types on the way to that query, which is
    exactly what the cache is keyed by. Prefixes are de-duplicated across queries,
    so common stems (many queries starting "goo") are warmed once.
    """
    prefixes = set()
    for query in queries:
        longest = min(len(query), max_prefix_length)
        for length in range(1, longest + 1):
            prefixes.add(query[:length])
    return list(prefixes)


def popular_prefixes(
    repository: SuggestionRepository,
    top_n: int,
    max_prefix_length: int,
) -> list[str]:
    """The prefixes that lead to the `top_n` most popular queries.

    Reads the popular queries and expands them into the prefixes a user types on
    the way to them. Lives outside SuggestionService (the warming caller already
    has the repository) so the service depends only on a cache and a ranker.
    """
    popular_queries = repository.top_query_texts(top_n)
    return prefixes_from_queries(popular_queries, max_prefix_length)


class SuggestionService:
    def __init__(
        self,
        cache: Cache,
        ranker: Ranker,
        namespace: str,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ):
        self._cache = cache
        self._ranker = ranker
        self._namespace = namespace
        self._ttl_seconds = ttl_seconds

    def suggest(self, prefix: str, limit: int = MAX_SUGGESTIONS) -> list[Suggestion]:
        normalized_prefix = normalize_prefix(prefix)
        if not normalized_prefix:
            return []

        cache_key = suggestion_cache_key(self._namespace, normalized_prefix)
        cached_value = self._cache.get(cache_key)
        if cached_value is not None:
            suggestions = self._suggestions_from_cache_value(cached_value)
        else:
            # Cache miss: read from the database and store the result so the next
            # request for this prefix is served from the cache.
            suggestions = self._load_and_cache(normalized_prefix, cache_key, self._ttl_seconds)

        return suggestions[:limit]

    def warm(self, prefixes: list[str], ttl_seconds: float) -> WarmReport:
        """Precompute and cache suggestions for an explicit list of prefixes.

        Each prefix is stored through the same cache the requests use, so the
        ring spreads the warmed entries across the cluster's nodes.
        """
        start = time.perf_counter()
        warmed_count = 0
        for prefix in prefixes:
            normalized_prefix = normalize_prefix(prefix)
            if not normalized_prefix:
                continue
            cache_key = suggestion_cache_key(self._namespace, normalized_prefix)
            self._load_and_cache(normalized_prefix, cache_key, ttl_seconds)
            warmed_count += 1
        return WarmReport(
            requested_prefixes=len(prefixes),
            warmed_prefixes=warmed_count,
            duration_seconds=time.perf_counter() - start,
        )

    def _load_and_cache(
        self, normalized_prefix: str, cache_key: str, ttl_seconds: float
    ) -> list[Suggestion]:
        suggestions = self._ranker.rank(normalized_prefix, MAX_SUGGESTIONS)
        self._cache.set(cache_key, self._to_cache_value(suggestions), ttl_seconds)
        return suggestions

    @staticmethod
    def _to_cache_value(suggestions: list[Suggestion]) -> list[dict]:
        # Store plain dictionaries rather than Suggestion objects, so a
        # Redis-backed node could hold the exact same value after JSON encoding.
        cache_value = []
        for suggestion in suggestions:
            cache_value.append(asdict(suggestion))
        return cache_value

    @staticmethod
    def _suggestions_from_cache_value(cache_value: list[dict]) -> list[Suggestion]:
        suggestions = []
        for item in cache_value:
            suggestions.append(Suggestion(query=item["query"], count=item["count"]))
        return suggestions
