-- Search typeahead — primary data store (SQLite).
-- Scope: basic implementation (60%). Recency / trending columns (20%) are a
-- later additive migration; see notes at the bottom of this file.
--
-- Design decisions (be ready to explain these in the viva):
--
--   * Single flat table. `query` is the natural entity; `total_count` and the
--     timestamps are all single-valued facts about that one query. This is
--     already in 3NF/BCNF — there is nothing to decompose for the basic case.
--
--   * `query` stores the text AS INGESTED (preserves original casing for the
--     suggestion dropdown). `query_norm` is a VIRTUAL generated column derived
--     from it via lower(trim(...)). VIRTUAL means it costs ZERO bytes in the
--     row -- it is computed on read -- yet it can still be indexed. This kills
--     the storage cost of keeping a second, normalized copy of every query.
--
--   * The UNIQUE index on `query_norm` does double duty:
--       1. It is the dedupe key -- one row per logical query, and the conflict
--          target for the INSERT ... ON CONFLICT upsert used by ingest + /search.
--       2. It backs prefix search. SQLite rewrites
--             WHERE query_norm LIKE 'pre%'
--          into an index RANGE SCAN (query_norm > 'pre' AND query_norm < 'prf'),
--          so /suggest does not scan all rows. COLLATE NOCASE is required for
--          LIKE to use the index under the default case_sensitive_like=OFF.

CREATE TABLE IF NOT EXISTS queries (
    id               INTEGER PRIMARY KEY,                                   -- aliases rowid (free)
    query            TEXT    NOT NULL,                                      -- as-ingested; display form
    query_norm       TEXT    GENERATED ALWAYS AS (lower(trim(query))) VIRTUAL,
    total_count      INTEGER NOT NULL DEFAULT 0,                            -- all-time popularity -> basic ranking
    last_searched_at INTEGER,                                               -- unix epoch secs; NULL until first /search
    created_at       INTEGER NOT NULL                                       -- unix epoch secs
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_queries_norm
    ON queries (query_norm COLLATE NOCASE);

-- Basic suggestion query (top-10, prefix-matched, count-sorted):
--   SELECT query, total_count
--   FROM   queries
--   WHERE  query_norm LIKE :prefix || '%'
--   ORDER  BY total_count DESC
--   LIMIT  10;
--
-- Later (trending, 20%) -- additive, no rewrite of the above:
--   ALTER TABLE queries ADD COLUMN recent_score     REAL    NOT NULL DEFAULT 0;
--   ALTER TABLE queries ADD COLUMN score_updated_at INTEGER;
-- then the enhanced ranking becomes ORDER BY (total_count + w * recent_score) DESC.
