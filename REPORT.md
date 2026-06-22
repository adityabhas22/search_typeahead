# Search Typeahead Project Report

Repository: https://github.com/adityabhas22/search_typeahead

Demo video: https://drive.google.com/drive/folders/1QH45bPBnfcEzjM75GMI9Q1nsnK8Yt-NH?usp=sharing

## 1. Architecture

```mermaid
flowchart TD
    UI[Browser typeahead UI]

    UI -->|GET /suggest| SUG[Suggestion service]
    UI -->|GET /trending| TRD[Trending service]
    UI -->|POST /search| SCH[Search service]

    SUG --> RING
    TRD --> RING

    subgraph Distributed cache
        RING{Consistent hash ring}
        RING --> N0[(cache node 0)]
        RING --> N1[(cache node 1)]
        RING --> N2[(cache node N)]
    end

    RING -->|miss| RNK[Ranker]
    RNK --> DB[(SQLite query counts)]
    RNK -->|trending only| RS[(Recency store buzz)]

    SCH --> BW[Batch writer buffer]
    SCH --> RS

    BW -. flush on interval .-> DB
    DW[Decay worker] -. decay tick .-> RS
```

The system has four parts: a frontend page, a FastAPI backend, a distributed cache in front of SQLite for reads, and a write path made of a batch writer and a recency store.

A `/suggest` request is served cache-aside. The suggestion service builds a cache key from the prefix, the consistent hash ring picks the node that owns that key, and that node is checked first. A hit returns the cached list. A miss runs a prefix scan in SQLite, caches the result with a TTL, and returns it. `/trending` uses the same path, but its ranker also reads the recency store and reorders the results by recent activity.

A `/search` request returns right away and records the query in two places. The batch writer buffers the count increment, and the recency store bumps the query's recent activity. One background worker flushes the buffer to SQLite on an interval. A second worker decays the recency scores so old spikes fade.

Each cache node is either an in-process dictionary (the default for local runs) or a Redis instance (the distributed setup). The same ring and the same code path serve both, because every node implements one small cache interface. The same idea applies to the store and the recency layer, which sit behind their own interfaces.

## 2. Dataset and loading

Source: the AOL search query log, aggregated into a query and count file. Two files are included: the full set of about 1.2 million unique queries, and a 100k subset for a lighter load. Each line is `query`, a tab, then `count`.

Load it from the repo root:

```bash
uv run --project backend python -m backend.db.ingest --dataset aol-full --rebuild
```

`--rebuild` drops the existing table first. Re-running without it adds to the existing counts, so pass it for a clean load. Ingestion streams the file, cleans each query (collapse whitespace, drop blanks, cap length), and upserts into SQLite so case and whitespace variants merge into one row.

## 3. API

| Method and path | Purpose | Response |
|---|---|---|
| `GET /suggest?q=<prefix>&limit=N` | Suggestions matching the prefix, sorted by all-time count | `{"suggestions":[{"query","count"}]}` |
| `GET /trending?q=<prefix>&limit=N` | Same suggestions reordered by recent activity | same shape |
| `GET /trending/top?n=N` | Current most active queries overall | `{"trending":[{"query","buzz"}]}` |
| `POST /search` body `{"query":"..."}` | Record a search | `{"message":"Searched"}` |
| `GET /cache/debug?prefix=<p>&ranking=popularity\|trending` | Which node owns the prefix, and whether it is cached | routing info |
| `GET /cache/stats` | Hit, miss, hit rate, and per-node key counts | stats |
| `GET /batch/stats` | Write-reduction counters | stats |

Interactive docs are at `/docs`.

## 4. Design choices and trade-offs

**Prefix-keyed cache.** Cache keys are prefixes, not full queries. Users share short prefixes, so a small set of hot keys covers most traffic. The cost is that a new search can leave a prefix list slightly stale until its TTL expires.

**Expiry by TTL.** The cache uses an absolute TTL rather than refreshing on read. Hot prefixes still expire and rebuild, which bounds how stale a result can be without extra bookkeeping. We accept eventual consistency between a search and when it appears in suggestions.

**Consistent hashing with virtual nodes.** Each node is placed on the ring many times, so keys spread evenly and adding or removing a node only remaps the keys on the neighbouring arc instead of the whole keyspace.

**Trending score.** The score is `log(1 + count) + w * log(1 + buzz)`. `buzz` is a per-query value, bumped on each search and decayed on a timer. Both terms use a log so a large all-time count cannot drown out a real recent spike, and a short burst cannot permanently outrank everything. The decay gives `buzz` a half-life, so old spikes fade on their own. Trending changes only the ordering, not the request path.

**Batch writes.** Search counts are buffered in memory and flushed on an interval, and repeated queries in that window collapse into one upsert. This turns many writes into a few. The trade-off is durability: a hard crash loses the counts buffered since the last flush. The buffer is flushed on graceful shutdown, so normal restarts and deploys keep their counts. This is acceptable for the demo, and a durable queue in front of the writer would remove the risk.

**Interfaces over concretes.** SQLite is the store, but the repository is an interface, so a Postgres version can replace it without changing any service. The cache and recency layers work the same way, which is why the in-memory and Redis backends share one code path.

## 5. Performance

Measured on the full 1.2 million row dataset, a single worker, and the in-memory cache.

- A cached suggestion is served in about 0.4 ms (p95 1 ms).
- An uncached short prefix scan in SQLite takes 6 to 14 ms, which is the cost the cache hides. Longer prefixes are well under 1 ms.
- Cache hit rate was 99.2% on a realistic prefix workload, and close to 100% with startup warming on.
- Keys spread evenly across the cache nodes through the ring, confirmed in `/cache/stats` and against the real Redis instances.
- Batch writes reduced database writes by 150x in a test of 300 searches across 2 distinct queries.
- One worker serves about 2,470 requests per second and is CPU bound, so throughput grows by adding workers or replicas.

Full method and numbers are in `docs/performance.md`.
