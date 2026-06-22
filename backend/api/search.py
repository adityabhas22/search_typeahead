import fastapi
from pydantic import BaseModel

from backend.deps import app_context

router = fastapi.APIRouter(tags=["search"])


class SearchRequest(BaseModel):
    query: str


@router.post("/search")
def search(request: SearchRequest):
    """Record the submitted query: buffer its count and bump its recency buzz."""
    app_context.search_service.record(request.query)
    return {"message": "Searched"}


@router.get("/batch/stats")
def batch_stats():
    """Batch-writer counters, including the searches-per-write reduction factor."""
    stats = app_context.batch_writer.stats()
    return {
        "searches_recorded": stats.searches_recorded,
        "queries_written": stats.queries_written,
        "increments_written": stats.increments_written,
        "searches_dropped": stats.searches_dropped,
        "buffered_queries": stats.buffered_queries,
        "write_reduction": round(stats.write_reduction, 2),
    }
