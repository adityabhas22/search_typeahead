"""Ingest a query dataset into the SQLite typeahead store.

Streams the source file (constant memory) and upserts each row, so duplicate /
case-variant queries are aggregated by the unique index on `query_norm`
exactly the way /search will aggregate them later.

Datasets
--------
  aol-top100k  processed/aol_top_100k_query_counts.tsv   query<TAB>count  (REAL counts; use this for the 60% demo)
  aol-full     processed/aol_query_counts.tsv            query<TAB>count  (~1.2M rows)
  orcas        raw/ORCAS Doctrain Queries.tsv            qid<TAB>query    (NO counts -> count=1; prefix vocab / scale only)

Why aol-top100k is the default: the 60% rubric requires suggestions sorted by
search count. ORCAS column 1 is a query *id*, not a frequency, so every ORCAS
row would tie at count=1 and the ranking would be meaningless. ORCAS is still
useful as a large prefix vocabulary -- load it with `--dataset orcas`.

Usage
-----
  cd backend
  uv run python -m db.ingest                      # loads aol-top100k (default)
  uv run python -m db.ingest --dataset orcas --limit 500000
  uv run python -m db.ingest --input some.tsv --format qc --rebuild
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

# Allow `python -m db.ingest` from backend/ and `python db/ingest.py`.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from backend.db.clean import clean_query
from backend.db.database import DB_PATH, connect, init_schema

BACKEND_ROOT = Path(__file__).resolve().parent.parent
PROCESSED = BACKEND_ROOT / "analysis" / "processed"
RAW = BACKEND_ROOT / "analysis" / "raw"

# name -> (path, format). format "qc" = query<TAB>count (+header); "orcas" = qid<TAB>query.
DATASETS: dict[str, tuple[Path, str]] = {
    "aol-top100k": (PROCESSED / "aol_top_100k_query_counts.tsv", "qc"),
    "aol-full": (PROCESSED / "aol_query_counts.tsv", "qc"),
    "orcas": (RAW / "ORCAS Doctrain Queries.tsv", "orcas"),
}

UPSERT = """
INSERT INTO queries (query, total_count, created_at)
VALUES (?, ?, ?)
ON CONFLICT (query_norm) DO UPDATE SET
    total_count = total_count + excluded.total_count;
"""

BATCH = 5_000


def iter_rows(path: Path, fmt: str, limit: int | None):
    """Yield (raw_query, count) tuples. Parsing only -- cleaning happens in load()."""
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        first = fh.readline()
        # qc files carry a "query\tcount" header; orcas has no header.
        if fmt == "qc" and first.strip().lower() != "query\tcount":
            fh.seek(0)  # no header after all -> rewind and treat line 1 as data
        emitted = 0
        for line in fh:
            line = line.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            if fmt == "qc":
                try:
                    count = int(parts[1])
                except ValueError:
                    continue
                query = parts[0]
            else:  # orcas: qid<TAB>query, no native count
                query = parts[1]
                count = 1
            yield query, count
            emitted += 1
            if limit is not None and emitted >= limit:
                return


def load(conn, path: Path, fmt: str, limit: int | None) -> tuple[int, int]:
    """Stream rows through clean_query() and upsert the survivors.

    Returns (rows_read, rows_dropped). Dropped rows are structural junk filtered
    by clean_query() -- see backend/db/clean.py.
    """
    now = int(time.time())
    read = dropped = 0
    batch: list[tuple[str, int, int]] = []
    cur = conn.cursor()
    t0 = time.time()
    for raw, count in iter_rows(path, fmt, limit):
        read += 1
        query = clean_query(raw)
        if query is None:
            dropped += 1
            continue
        batch.append((query, count, now))
        if len(batch) >= BATCH:
            cur.executemany(UPSERT, batch)
            batch.clear()
        if read % 100_000 == 0:
            conn.commit()
            print(f"  ... {read:,} read, {dropped:,} dropped ({read / (time.time() - t0):,.0f}/s)")
    if batch:
        cur.executemany(UPSERT, batch)
    conn.commit()
    return read, dropped


def verify(conn, sample_prefixes=("face", "you", "git", "the")) -> None:
    total = conn.execute("SELECT COUNT(*) FROM queries").fetchone()[0]
    print(f"\nStored {total:,} unique queries.")
    for pfx in sample_prefixes:
        rows = conn.execute(
            "SELECT query, total_count FROM queries "
            "WHERE query_norm LIKE ? || '%' ORDER BY total_count DESC LIMIT 5",
            (pfx,),
        ).fetchall()
        shown = ", ".join(f"{r['query']!r}={r['total_count']:,}" for r in rows) or "(no matches)"
        print(f"  /suggest?q={pfx:<5} -> {shown}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Ingest a query dataset into the typeahead SQLite store.")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--dataset", choices=sorted(DATASETS), default="aol-top100k")
    src.add_argument("--input", type=Path, help="Custom TSV path (requires --format).")
    ap.add_argument("--format", choices=("qc", "orcas"), help="Format for --input.")
    ap.add_argument("--db", type=Path, default=DB_PATH)
    ap.add_argument("--limit", type=int, help="Cap rows read (handy for ORCAS).")
    ap.add_argument("--rebuild", action="store_true", help="Drop existing table first.")
    args = ap.parse_args()

    if args.input:
        if not args.format:
            ap.error("--input requires --format {qc,orcas}")
        path, fmt = args.input, args.format
    else:
        path, fmt = DATASETS[args.dataset]

    if not path.exists():
        ap.error(f"dataset file not found: {path}")

    conn = connect(args.db)
    if args.rebuild:
        conn.execute("DROP TABLE IF EXISTS queries;")
        conn.commit()
    init_schema(conn)

    print(f"Ingesting {path.name} (format={fmt}) -> {args.db}")
    t0 = time.time()
    read, dropped = load(conn, path, fmt, args.limit)
    elapsed = time.time() - t0
    size_mb = args.db.stat().st_size / 1e6
    print(
        f"Read {read:,} rows ({dropped:,} dropped as junk) in {elapsed:.1f}s. "
        f"DB size: {size_mb:.1f} MB."
    )
    verify(conn)
    conn.close()


if __name__ == "__main__":
    main()
