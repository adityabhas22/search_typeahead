# Search Typeahead

A search typeahead system: suggest popular queries as you type, record searches to
update popularity, serve suggestions from a **distributed cache** routed by a
**consistent-hash ring**, reduce DB writes with **batch coalescing**, and rank by
**recency-aware "trending"** on top of all-time popularity.

The focus is the backend data-system: how query→count data is stored, how
suggestions are served with low latency, how the cache is distributed, and how
write pressure is reduced.

## Quick start (local, no Docker)

Uses the in-memory cache backend — nothing to install but the Python deps.

```bash
# from the repo root
uv sync --project backend                                                   # create venv + install deps
uv run --project backend python -m backend.db.ingest --dataset aol-full --rebuild   # build the SQLite DB
uv run --project backend uvicorn backend.app:app --host 0.0.0.0 --port 8000
```

Then open **http://localhost:8000** (the typeahead UI) or **/docs** (interactive API).

- `--rebuild` is **required** — re-running ingest without it double-counts (it adds to existing counts).
- Omit `--dataset aol-full` to load the lighter 100k subset (`aol-top100k`, the default) instead of the full ~1.2M.

## Run with Docker (distributed Redis)

Brings up N standalone Redis instances + a dedicated recency Redis + the app. The app
shards cache keys across the Redis instances using **its own consistent-hash ring**
(not Redis Cluster — that's the routing the assignment asks us to implement).

```bash
docker pull redis:7-alpine python:3.12-slim   # pre-pull to avoid registry stalls
docker compose up --build
```

The DB is baked into the image at build time, so no host setup is needed. Scale the
cluster by adding `redis-N` services and appending them to `REDIS_NODES`.

## APIs

| Endpoint | Purpose |
|---|---|
| `GET /suggest?q=<prefix>&limit=N` | Suggestions ranked by all-time count (the basic ranking) |
| `GET /trending?q=<prefix>&limit=N` | Suggestions reordered by recency (`log(1+count) + w·log(1+buzz)`) |
| `GET /trending/top?n=N` | Global "hot right now" leaderboard |
| `POST /search` `{"query": "..."}` | Record a search (returns `{"message":"Searched"}`) |
| `GET /cache/debug?prefix=<p>&ranking=popularity\|trending` | Which node owns the prefix + whether it's cached |
| `GET /cache/stats` | Cache hit/miss/hit-rate + per-node key distribution |
| `GET /batch/stats` | Batch write-reduction counters |

## Dataset

[AOL search query log](https://en.wikipedia.org/wiki/AOL_search_log_data_leak) — real
queries with frequencies. Two pre-aggregated `query<TAB>count` files live under
`backend/analysis/processed/`:

- `aol_query_counts.tsv` — full, ~1.2M unique queries (`--dataset aol-full`)
- `aol_top_100k_query_counts.tsv` — top 100k (`--dataset aol-top100k`, the default)

Ingestion (the command above) cleans each query (collapse whitespace, drop junk like
the `-` blank-query sentinel, cap length) and upserts into SQLite. The DB
(`backend/db/typeahead.sqlite3`) is git-ignored and rebuilt from the TSV.

## Architecture

```
frontend/                 vanilla HTML/CSS/JS typeahead (debounced) + cache inspector
backend/
  api/                    FastAPI routers: /suggest, /search, /trending, /cache
  app.py, deps.py         FastAPI app + the composition root (the one place concrete types are named)
  config.py               all tunables, read from env
  cache/                  consistent_hashing.py (the ring) + Cache protocol +
                          InMemoryCache / RedisCache / DistributedCache (ring + nodes)
  recency/                RecencyStore protocol + in-memory / Redis (sorted-set) "buzz" store
  db/                     SQLite schema, repository, dataset ingest, query cleaning
  services/               SuggestionService (cache-aside), Ranker (popularity/trending),
                          BatchWriter, SearchService (search fan-out), PeriodicWorker
docs/trending-design.md   deep design notes for the trending/recency layer
```

Request flow: `/suggest` → cache (sharded by prefix via the ring) → on miss, the
ranker reads the SQLite prefix-scan (and, for trending, the recency store), caches the
result with a TTL, returns it. `/search` fans out to the batch writer (durable counts)
and the recency store (buzz). A background worker flushes the batch buffer; another
decays the buzz.

## Configuration (environment variables)

| Var | Default | Meaning |
|---|---|---|
| `CACHE_BACKEND` | `memory` | `memory` (in-process nodes) or `redis` |
| `REDIS_NODES` | — | `host:port,...` of the cache shards (when redis) |
| `REDIS_RECENCY` | — | `host:port` of the recency store (when redis) |
| `CACHE_NODE_COUNT` | `5` | logical in-memory cache nodes |
| `CACHE_TTL_SECONDS` | `30` | suggestion cache TTL (also the max trending staleness) |
| `WARM_ON_STARTUP` | `false` | pre-warm the popular prefixes at boot |
| `BATCH_THRESHOLD` | `1` | persist every search's count; set higher for admission control (drop one-offs) |
| `BATCH_FLUSH_INTERVAL_SECONDS` | `5` | batch flush cadence |
| `TRENDING_WEIGHT` | `2.0` | recency weight in the trending blend |
| `RECENCY_HALF_LIFE_SECONDS` | `14400` | how long a trend lingers (4h) |

## Performance

On the full 1.2M dataset, single worker, in-memory cache:

- **~0.4 ms** to serve a cached suggestion (vs. 6–14 ms for an uncached short-prefix DB scan)
- **99.2%** cache hit rate on a realistic prefix workload
- **150×** fewer DB writes via batch coalescing
- Even key spread across cache nodes via the consistent-hash ring

Full methodology and numbers in [`docs/performance.md`](docs/performance.md); the
`/cache/stats` and `/batch/stats` endpoints expose these live.
