"""Buffers search submissions and writes only the queries that prove popular.

A search is added to an in-memory buffer instead of being written to the database
on every request. A flush -- driven on a timer by a PeriodicWorker -- then:

  * promotes a query to the database once it has been searched at least
    `threshold` times (a single bulk write for the whole batch), and
  * drops a query that has gone quiet for `idle_window_seconds` without reaching
    the threshold -- the one-off searches that would never rank as a suggestion.

This trades exactness for a much smaller, cleaner write load: repeated searches
are coalesced, and the long tail of single searches never touches the database.
`total_count` therefore becomes an approximate, admission-controlled popularity
counter, not an exact tally.

Anything buffered but not yet flushed is lost if the process dies. That is an
accepted trade-off -- a crash loses at most one flush interval of counts, and no
write-ahead log is kept.

The class is thread-safe: record() runs on request threads while flush() runs on
the worker thread, so a lock guards the buffer and the counters.
"""

import threading
import time
from dataclasses import dataclass

from backend.db.repository import SuggestionRepository


@dataclass
class _BufferEntry:
    pending_count: int
    last_hit_time: float


@dataclass(frozen=True)
class BatchStats:
    searches_recorded: int  # searches buffered (after cleaning)
    queries_written: int  # query upserts performed across all flushes
    increments_written: int  # total count actually written to the database
    searches_dropped: int  # increments evicted as idle one-offs
    buffered_queries: int  # queries currently waiting in the buffer

    @property
    def write_reduction(self) -> float:
        """Searches per database upsert -- the write-reduction factor."""
        if self.queries_written == 0:
            return 0.0
        return self.searches_recorded / self.queries_written


class BatchWriter:
    def __init__(
        self,
        repository: SuggestionRepository,
        threshold: int,
        idle_window_seconds: float,
        clock=time.monotonic,
    ):
        self._repository = repository
        self._threshold = threshold
        self._idle_window_seconds = idle_window_seconds
        self._clock = clock

        self._buffer: dict[str, _BufferEntry] = {} #(query: _BufferEntry)
        self._lock = threading.Lock()

        self._searches_recorded = 0
        self._queries_written = 0
        self._increments_written = 0
        self._searches_dropped = 0

    def record(self, query: str) -> None:
        """Buffer one occurrence of `query`. The caller (SearchService) has already
        cleaned it, so this only aggregates and counts."""
        now = self._clock()
        with self._lock:
            entry = self._buffer.get(query)
            if entry is None:
                self._buffer[query] = _BufferEntry(pending_count=1, last_hit_time=now)
            else:
                entry.pending_count += 1
                entry.last_hit_time = now
            self._searches_recorded += 1

    def flush(self) -> None:
        """Promote queries at/over the threshold, drop idle one-offs, keep the rest."""
        to_write = self._take_writable()
        if to_write:
            # The database write happens outside the lock so it does not block
            # requests that are buffering searches while we write.
            self._repository.apply_increments(to_write)

    def _take_writable(self) -> dict[str, int]:
        now = self._clock()
        to_write: dict[str, int] = {}
        with self._lock:
            for query in list(self._buffer.keys()):
                entry = self._buffer[query]
                if entry.pending_count >= self._threshold:
                    to_write[query] = entry.pending_count
                    del self._buffer[query]
                elif now - entry.last_hit_time >= self._idle_window_seconds:
                    self._searches_dropped += entry.pending_count
                    del self._buffer[query]
            self._queries_written += len(to_write)
            self._increments_written += sum(to_write.values())
        return to_write

    def stats(self) -> BatchStats:
        with self._lock:
            return BatchStats(
                searches_recorded=self._searches_recorded,
                queries_written=self._queries_written,
                increments_written=self._increments_written,
                searches_dropped=self._searches_dropped,
                buffered_queries=len(self._buffer),
            )
