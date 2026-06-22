import fastapi

from backend.deps import app_context
from backend.services.suggestions import suggestion_cache_key
from backend.text import normalize_prefix

router = fastapi.APIRouter(prefix="/cache", tags=["cache"])


@router.get("/debug")
def cache_debug(prefix: str = "", ranking: str = "popularity"):
    """Show which node owns `prefix` and whether it is currently cached.

    `ranking` selects which namespace to inspect ("popularity" or "trending").
    Uses contains(), not get(), so inspecting the cache does not record a hit or
    miss and therefore cannot distort the stats below.
    """
    cache = app_context.cache
    normalized_prefix = normalize_prefix(prefix)
    cache_key = suggestion_cache_key(ranking, normalized_prefix)
    return {
        "prefix": prefix,
        "ranking": ranking,
        "normalized_prefix": normalized_prefix,
        "cache_key": cache_key,
        "node": cache.node_for(cache_key),
        "cached": cache.contains(cache_key),
    }


@router.get("/stats")
def cache_stats():
    """Cluster-wide hit/miss/hit-rate plus the per-node breakdown."""
    cache = app_context.cache
    overall = cache.stats()

    nodes = {}
    for node_id, node_stats in cache.stats_by_node().items():
        nodes[node_id] = {
            "hits": node_stats.hits,
            "misses": node_stats.misses,
            "keys": node_stats.keys,
        }

    return {
        "total": {
            "hits": overall.hits,
            "misses": overall.misses,
            "keys": overall.keys,
            "hit_rate": round(overall.hit_rate, 4),
        },
        "nodes": nodes,
    }
