"""SQLite connection + schema helpers for the typeahead data store.

Uses the stdlib `sqlite3` (no ORM) on purpose: the assignment requires being
able to explain the core data layer, and raw SQL keeps the prefix-scan and
upsert logic visible rather than hidden behind an ORM.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

DB_DIR = Path(__file__).resolve().parent
DB_PATH = DB_DIR / "typeahead.sqlite3"
SCHEMA_PATH = DB_DIR / "schema.sql"


def connect(db_path: Path | str = DB_PATH, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open a connection with the PRAGMAs we want everywhere.

    WAL lets reads (suggest) run concurrently with writes (batch flush) without
    blocking each other

    The API passes check_same_thread=False so one connection can serve FastAPI's
    threadpool. That is safe for this demo because reads dominate and are served
    from the cache; a production build would use a connection per thread or a
    small pool instead.
    """
    conn = sqlite3.connect(db_path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Apply schema.sql. Idempotent (IF NOT EXISTS throughout)."""
    conn.executescript(SCHEMA_PATH.read_text()) #read the schema.sql file and execute it
    conn.commit()
