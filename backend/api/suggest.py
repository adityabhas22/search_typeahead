from dataclasses import asdict

import fastapi

from backend.deps import app_context

router = fastapi.APIRouter(tags=["suggest"])


@router.get("/suggest")
def suggest(q: str = "", limit: int = 10):
    """Return up to `limit` suggestions for the prefix `q`, most-searched first."""
    suggestions = app_context.suggestion_service.suggest(q, limit)
    return {"suggestions": [asdict(suggestion) for suggestion in suggestions]}
       