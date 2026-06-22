import logging
from contextlib import asynccontextmanager
from pathlib import Path

import fastapi
from fastapi.staticfiles import StaticFiles

from backend.api import cache, search, suggest, trending
from backend.deps import app_context
from backend.services.suggestions import popular_prefixes

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("typeahead")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(app: fastapi.FastAPI):
    config = app_context.config

    app_context.batch_flush_worker.start()
    logger.info(
        "Batch writer started (threshold=%s, flush every %ss, idle window %ss).",
        config.batch_threshold,
        config.batch_flush_interval_seconds,
        config.batch_idle_window_seconds,
    )

    app_context.decay_worker.start()
    logger.info(
        "Recency decay worker started (every %ss, half-life %ss).",
        config.recency_decay_interval_seconds,
        config.recency_half_life_seconds,
    )

    if config.warm_on_startup:
        logger.info(
            "Warming cache (top_n=%s, max_prefix_length=%s)...",
            config.warm_top_n,
            config.warm_max_prefix_length,
        )
        prefixes = popular_prefixes(
            app_context.repository,
            top_n=config.warm_top_n,
            max_prefix_length=config.warm_max_prefix_length,
        )
        report = app_context.suggestion_service.warm(prefixes, config.warm_ttl_seconds)
        logger.info(
            "Warmed %s/%s prefixes in %.1fs.",
            report.warmed_prefixes,
            report.requested_prefixes,
            report.duration_seconds,
        )
    else:
        logger.info("Startup warming disabled (set WARM_ON_STARTUP=true to enable).")

    yield

    app_context.batch_flush_worker.stop()
    app_context.batch_writer.flush()  # final drain after the worker has stopped
    app_context.decay_worker.stop()
    logger.info("Batch writer and decay worker stopped.")


app = fastapi.FastAPI(title="Search Typeahead", lifespan=lifespan)

app.include_router(suggest.router)
app.include_router(search.router)
app.include_router(cache.router)
app.include_router(trending.router)

# Serve the frontend at /. Mounted last so the API routes above take precedence.
app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
