"""The search write path: the single place that handles "a search happened".

A submitted search fans out to two consumers -- the batch writer (durable counts,
admission-controlled) and the recency store (buzz, every search). This is the
simple, in-process version of putting search events on a message queue: if this
were a microservice world, both consumers would subscribe to a search-event topic
instead.

The query is cleaned once here, so a junk submission is dropped before it reaches
either consumer, and buzz is keyed by the normalized query so it lines up with the
candidates the trending ranker looks up.
"""

from backend.db.clean import clean_query
from backend.recency.base import RecencyStore
from backend.services.batch_writer import BatchWriter
from backend.text import normalize_prefix


class SearchService:
    def __init__(self, batch_writer: BatchWriter, recency_store: RecencyStore):
        self._batch_writer = batch_writer
        self._recency_store = recency_store

    def record(self, raw_query: str) -> None:
        cleaned = clean_query(raw_query)
        if cleaned is None:
            return  # junk: counts and buzz both skip it

        self._batch_writer.record(cleaned)               # durable count (admission-controlled)
        self._recency_store.bump(normalize_prefix(cleaned))  # buzz (every search)
