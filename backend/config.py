"""Application configuration, read once from environment variables.

Keeping every tunable here -- with sensible defaults -- means Docker (or a local
shell) can adjust the cache size, backend, TTLs, and startup warming without code
changes. Read the values through AppConfig.from_env() at the composition root.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from backend.db.database import DB_PATH


def _get_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return int(value) if value is not None else default


def _get_float(name: str, default: float) -> float:
    value = os.environ.get(name)
    return float(value) if value is not None else default


def _get_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _get_str_tuple(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    value = os.environ.get(name)
    if not value:
        return default
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class AppConfig:
    db_path: Path = DB_PATH

    # Cache cluster (in-memory backend)
    cache_node_count: int = 5
    cache_ttl_seconds: float = 30.0

    # Cache backend: "memory" (in-process nodes) or "redis" (one Redis per node).
    # When "redis", redis_nodes lists the host:port of each instance and the
    # consistent-hash ring shards keys across them.
    cache_backend: str = "memory"
    redis_nodes: tuple[str, ...] = ()

    # Startup warming. Off by default so the dev server restarts instantly;
    # set WARM_ON_STARTUP=true for a demo that boots with a hot cache.
    warm_on_startup: bool = False
    warm_top_n: int = 100_000
    warm_max_prefix_length: int = 6
    warm_ttl_seconds: float = 600.0

    # Batch writer: searches are buffered and flushed in aggregate. threshold=1
    # persists every query's count (the basic requirement); set it higher to turn
    # on admission control -- promote a query only after N searches and drop the
    # one-offs idle for batch_idle_window_seconds. Sweep flushes every
    # batch_flush_interval_seconds.
    batch_threshold: int = 1
    batch_idle_window_seconds: float = 30.0
    batch_flush_interval_seconds: float = 5.0

    # Recency / trending. buzz halves every recency_half_life_seconds; the decay
    # tick runs every recency_decay_interval_seconds. recency_redis is the single
    # dedicated instance used when cache_backend == "redis".
    recency_half_life_seconds: float = 14400.0  # 4 hours
    recency_decay_interval_seconds: float = 60.0
    recency_redis: str = ""
    # Both score terms are log-dampened, so weight is scale-independent: how much
    # a 10x jump in recent activity is worth relative to all-time popularity.
    trending_weight: float = 2.0
    trending_candidate_pool_size: int = 200

    @classmethod
    def from_env(cls) -> "AppConfig":
        return cls(
            cache_node_count=_get_int("CACHE_NODE_COUNT", 5),
            cache_ttl_seconds=_get_float("CACHE_TTL_SECONDS", 30.0),
            cache_backend=os.environ.get("CACHE_BACKEND", "memory").strip().lower(),
            redis_nodes=_get_str_tuple("REDIS_NODES", ()),
            warm_on_startup=_get_bool("WARM_ON_STARTUP", False),
            warm_top_n=_get_int("WARM_TOP_N", 100_000),
            warm_max_prefix_length=_get_int("WARM_MAX_PREFIX_LENGTH", 6),
            warm_ttl_seconds=_get_float("WARM_TTL_SECONDS", 600.0),
            batch_threshold=_get_int("BATCH_THRESHOLD", 1),
            batch_idle_window_seconds=_get_float("BATCH_IDLE_WINDOW_SECONDS", 30.0),
            batch_flush_interval_seconds=_get_float("BATCH_FLUSH_INTERVAL_SECONDS", 5.0),
            recency_half_life_seconds=_get_float("RECENCY_HALF_LIFE_SECONDS", 14400.0),
            recency_decay_interval_seconds=_get_float("RECENCY_DECAY_INTERVAL_SECONDS", 60.0),
            recency_redis=os.environ.get("REDIS_RECENCY", "").strip(),
            trending_weight=_get_float("TRENDING_WEIGHT", 2.0),
            trending_candidate_pool_size=_get_int("TRENDING_CANDIDATE_POOL_SIZE", 200),
        )
