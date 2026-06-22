from dataclasses import asdict

import fastapi

from backend.deps import app_context

router = fastapi.APIRouter(tags=["trending"])


@router.get("/trending")
def trending(q: str = "", limit: int = 10):
    """Recency-aware suggestions for prefix `q`: the popular candidates for the
    prefix, reordered by `log(1+count) + w*log(1+buzz)`."""
    suggestions = app_context.trending_service.suggest(q, limit)
    return {"suggestions": [asdict(suggestion) for suggestion in suggestions]}


@router.get("/trending/top")
def trending_top(n: int = 10):
    """The global 'hot right now' leaderboard -- top queries by recent buzz."""
    return {
        "trending": [
            {"query": query, "buzz": round(buzz, 2)}
            for query, buzz in app_context.recency_store.top(n)
        ]
    }
