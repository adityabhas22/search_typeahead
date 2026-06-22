"""The composition root: build the concrete cache, repository, and service.

This is the ONE place that names concrete classes. The API imports the wired
`app_context` and reaches for what it needs through it, so replacing the
in-memory cache with Redis, or SQLite with Postgres, is a change in this file
(plus config) and nowhere else.

`cache` is typed as the concrete DistributedCache (not the Cache protocol)
because the /cache/debug and /cache/stats endpoints need its node_for() and
stats_by_node() methods, which are intentionally not part of the Cache contract.
"""

from dataclasses import dataclass

from backend.cache.base import Cache
from backend.cache.distributed import DistributedCache
from backend.cache.in_memory import InMemoryCache
from backend.cache.redis_cache import RedisCache
from backend.config import AppConfig
from backend.db.database import connect
from backend.db.repository import SqliteSuggestionRepository, SuggestionRepository
from backend.recency.base import RecencyStore
from backend.recency.in_memory import InMemoryRecencyStore
from backend.recency.redis_store import RedisRecencyStore
from backend.services.batch_writer import BatchWriter
from backend.services.periodic_worker import PeriodicWorker
from backend.services.ranker import PopularityRanker, TrendingRanker
from backend.services.search_service import SearchService
from backend.services.suggestions import SuggestionService


@dataclass(frozen=True)
class AppContext:
    config: AppConfig
    cache: DistributedCache
    repository: SuggestionRepository
    suggestion_service: SuggestionService
    trending_service: SuggestionService
    batch_writer: BatchWriter
    batch_flush_worker: PeriodicWorker
    recency_store: RecencyStore
    search_service: SearchService
    decay_worker: PeriodicWorker


def _split_address(address: str) -> tuple[str, int]:
    host, port = address.rsplit(":", 1)
    return host, int(port)


def _build_recency_store(config: AppConfig) -> RecencyStore:
    """Build the recency store. The per-tick decay factor is derived so buzz
    halves every recency_half_life_seconds given a tick every decay interval."""
    decay_factor = 0.5 ** (config.recency_decay_interval_seconds / config.recency_half_life_seconds)
    if config.cache_backend == "redis":
        if not config.recency_redis:
            raise ValueError("CACHE_BACKEND=redis requires REDIS_RECENCY (host:port)")
        host, port = _split_address(config.recency_redis)
        return RedisRecencyStore(host, port, decay_factor)
    return InMemoryRecencyStore(decay_factor)


def _build_cache(config: AppConfig) -> DistributedCache:
    """Build the cache cluster from config.

    The node *type* depends on the backend, but the DistributedCache and its
    consistent-hash ring are identical either way -- that is the whole point of
    the Cache protocol. Each node id is what the ring hashes on and what
    /cache/debug reports as the owner of a prefix.
    """
    nodes: dict[str, Cache] = {}
    if config.cache_backend == "redis":
        if not config.redis_nodes:
            raise ValueError("CACHE_BACKEND=redis requires REDIS_NODES (host:port,...)")
        for address in config.redis_nodes:
            host, port = _split_address(address)
            nodes[address] = RedisCache(host, port)
    else:
        for index in range(config.cache_node_count):
            nodes[f"node-{index}"] = InMemoryCache()
    return DistributedCache(nodes)


def build_app_context(config: AppConfig) -> AppContext:
    connection = connect(config.db_path, check_same_thread=False)
    repository = SqliteSuggestionRepository(connection)
    cache = _build_cache(config)
    recency_store = _build_recency_store(config)

    suggestion_service = SuggestionService(
        cache,
        PopularityRanker(repository),
        namespace="popularity",
        ttl_seconds=config.cache_ttl_seconds,
    )
    trending_ranker = TrendingRanker(
        repository,
        recency_store,
        weight=config.trending_weight,
        candidate_pool_size=config.trending_candidate_pool_size,
    )
    trending_service = SuggestionService(
        cache,
        trending_ranker,
        namespace="trending",
        ttl_seconds=config.cache_ttl_seconds,
    )
    batch_writer = BatchWriter(
        repository,
        threshold=config.batch_threshold,
        idle_window_seconds=config.batch_idle_window_seconds,
    )
    batch_flush_worker = PeriodicWorker(
        interval_seconds=config.batch_flush_interval_seconds,
        task=batch_writer.flush,
        name="batch-writer",
    )
    decay_worker = PeriodicWorker(
        interval_seconds=config.recency_decay_interval_seconds,
        task=recency_store.decay,
        name="recency-decay",
    )
    search_service = SearchService(batch_writer, recency_store)
    return AppContext(
        config=config,
        cache=cache,
        repository=repository,
        suggestion_service=suggestion_service,
        trending_service=trending_service,
        batch_writer=batch_writer,
        batch_flush_worker=batch_flush_worker,
        recency_store=recency_store,
        search_service=search_service,
        decay_worker=decay_worker,
    )


# Built once from the environment, imported by the API layer.
app_context = build_app_context(AppConfig.from_env())
