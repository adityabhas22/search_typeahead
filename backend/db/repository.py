"""The data-access contract for suggestions, and its SQLite implementation.

The protocol is shaped by what the service needs -- suggestions, warming inputs,
and batched count increments -- not by the fact that the store happens to be SQL.
Services depend on `SuggestionRepository`, so a Postgres (or other) implementation
can replace the SQLite one without any caller changing.
"""

import sqlite3
import threading
import time
from typing import Protocol

from backend.domain import Suggestion


class SuggestionRepository(Protocol):
    def top_suggestions(self, prefix: str, limit: int = 10) -> list[Suggestion]:
        """Return up to `limit` queries starting with `prefix`, most-searched first.

        `prefix` is expected to be already normalized (lowercased, whitespace
        collapsed) by the caller. It is matched directly against the normalized
        query column, so normalizing at the serving boundary keeps this method
        free of presentation concerns and guarantees the prefix used here is the
        same string the caller used to build the cache key.
        """
        ...

    def top_query_texts(self, limit: int) -> list[str]:
        """Return the normalized text of the `limit` most-searched queries.

        Used at startup to derive which prefixes are worth warming.
        """
        ...

    def apply_increments(self, increments: dict[str, int]) -> None:
        """Add each count to its query's total in one batch (inserting new queries).

        The keys are expected to be already cleaned, as the batch writer cleans a
        query when it buffers it. This is the flush target for the batch writer.
        """
        ...


# The prefix scan. The whole "face%" pattern is bound as a single parameter (not
# built with `? || '%'` in SQL), because only then can SQLite use the index on
# query_norm to turn this into a range scan instead of reading every row.
_TOP_SUGGESTIONS_SQL = """
SELECT query, total_count
FROM   queries
WHERE  query_norm LIKE ? ESCAPE '!'
ORDER  BY total_count DESC, query_norm
LIMIT  ?
"""

# The most-searched queries, used to derive which prefixes to warm at startup.
_TOP_QUERIES_SQL = """
SELECT query_norm
FROM   queries
ORDER  BY total_count DESC
LIMIT  ?
"""

# Add a batch of increments. Same upsert shape as a single search, but the value
# added is the buffered count rather than always 1.
_APPLY_INCREMENTS_SQL = """
INSERT INTO queries (query, total_count, last_searched_at, created_at)
VALUES (?, ?, ?, ?)
ON CONFLICT (query_norm) DO UPDATE SET
    total_count = total_count + excluded.total_count,
    last_searched_at = excluded.last_searched_at
"""


def _escape_like_wildcards(prefix: str) -> str:
    """Escape the characters LIKE treats specially so the prefix matches literally.

    `%` and `_` are LIKE wildcards; without escaping, a prefix like "100%" would
    match far more than intended. We use `!` as the escape character (paired with
    `ESCAPE '!'` in the SQL) and escape `!` itself first so it cannot be doubled
    accidentally.
    """
    escaped = prefix.replace("!", "!!")
    escaped = escaped.replace("%", "!%")
    escaped = escaped.replace("_", "!_")
    return escaped


class SqliteSuggestionRepository(SuggestionRepository):
    def __init__(self, connection: sqlite3.Connection):
        self._connection = connection
        # The connection is shared across FastAPI's threadpool and the batch flush
        # worker; a sqlite3 connection is not safe for concurrent use, so this lock
        # serialises access. Reads are mostly cache-served, so contention is low; a
        # production build would use a connection per thread (or a pool) for true
        # read concurrency.
        self._lock = threading.Lock()

    def top_suggestions(self, prefix: str, limit: int = 10) -> list[Suggestion]:
        if not prefix:
            return []

        like_pattern = _escape_like_wildcards(prefix) + "%"
        with self._lock:
            rows = self._connection.execute(_TOP_SUGGESTIONS_SQL, (like_pattern, limit)).fetchall()

        suggestions = []
        for row in rows:
            suggestions.append(Suggestion(query=row["query"], count=row["total_count"]))
        return suggestions

    def top_query_texts(self, limit: int) -> list[str]:
        with self._lock:
            rows = self._connection.execute(_TOP_QUERIES_SQL, (limit,)).fetchall()
        query_texts = []
        for row in rows:
            query_texts.append(row["query_norm"])
        return query_texts

    def apply_increments(self, increments: dict[str, int]) -> None:
        now_seconds = int(time.time())
        rows = [(query, count, now_seconds, now_seconds) for query, count in increments.items()]
        with self._lock:
            self._connection.executemany(_APPLY_INCREMENTS_SQL, rows)
            self._connection.commit()
