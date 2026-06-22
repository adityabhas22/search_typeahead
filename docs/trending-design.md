# Trending search — design notes

A record of how we landed on the recency-aware ranking, so we don't re-derive it
later. The popularity-only suggestions (the 60%) already work; this is the design
for the trending layer on top.

## What we're building

The same `/suggest` endpoint, but the ranking blends *recent* activity with
all-time popularity — so something being searched a lot right now climbs, and a
brief spike fades back down instead of ranking forever.

The score for a query is:

    score = log(1 + total_count) + w · log(1 + buzz)

- `total_count` — all-time count, already in the DB.
- `buzz` — a per-query "how much lately" number that decays over time (the new bit).
- `w` — how loud recency is, relative to popularity.

**Why `log` on *both* terms.** `total_count` spans 1 → tens of thousands, and
`buzz` accumulates to hundreds-to-thousands for actively-searched queries (a slow
leak means it piles up). If either term were linear it would swamp the other — a
raw `buzz` of 300 buries any `log(count)`, turning the blend into pure recency.
Log-dampening both puts them on the same ~0–10 scale, which does two things:

- it lets a recency boost actually *reorder* the popular head (squashing google's
  huge lead is what makes room for it), and
- it makes `w` **interpretable and traffic-independent** — "how much a 10× jump in
  recent activity is worth relative to all-time popularity" — instead of a magic
  number you re-tune every time traffic or the half-life changes. Default `w = 2`.

(The 0–10 range isn't a resolution limit: ranking only cares about *order*, which
any monotonic rescaling preserves, and floats distinguish `log(2676)` from
`log(2677)` fine. The real knob is the dampening *shape* — `log` for "recency
reorders easily", `sqrt`/linear for "popularity is harder to move" — not the scale.)

## buzz, concretely

One number per query. Searches add to it; time decays it:

- search → `buzz += 1` (or `+=` the batched count)
- every tick → `buzz *= decay_factor`, and drop it once it's ~0

So `buzz` tracks the recent search *rate*, not the lifetime total. A steadily
searched query settles at a stable buzz; a one-off spike rises then leaks away. The
leak is the whole point — it's what makes "recent" mean recent, and what stops a
one-hour viral spike from ranking forever.

## The decisions that mattered

**Boost, not dominate.** Recency *reorders the already-popular set* for a prefix;
it doesn't let a zero-history query rocket to #1. We take the top candidates by
count and re-rank those by the blended score. This is safe because anything that
genuinely trends gets searched a lot, which builds its `total_count`, which pulls
it into the candidate pool on its own — so we still catch real trends, just not the
transient spike of a brand-new term (which fades before it matters). The
candidate-pool size is a dial if we ever want to look deeper.

**buzz lives in Redis, not the DB.** This was the big one. `buzz` is hot,
ephemeral, and changes constantly — the DB is built for cold, durable, keep-forever
data. Storing buzz in SQLite means paying WAL/fsync durability costs for data we'd
happily lose on restart, plus a decay write-churn the DB never had. Redis is the
right tool: a sorted set gives O(1) bumps, fast multi-reads for the candidates, and
a free "trending now" leaderboard for the UI. No schema change either. The trade:
the recompute now reads two stores (counts from the DB, buzz from Redis), and buzz
is lost on restart — fine, it refills from live traffic within one window.

**buzz is one Redis sorted set, not sharded on the ring.** The consistent-hash ring
exists to spread a *big* keyspace across machines. buzz isn't big — it's only the
few thousand *currently active* queries, kilobytes. Sharding it would buy nothing
and make its two key operations expensive (candidate reads become scatter-gather,
the leaderboard becomes a distributed top-K). So the suggestion cache rides the
ring (it's big); buzz sits on a single node (it's small). If it ever outgrows one
node, we shard by query and eat the scatter-gather — not now. (We also considered
co-locating buzz with the cache for faster blends. It can't work: the cache shards
by *prefix*, buzz is keyed by *query*, and one query feeds many prefixes scattered
across the ring — there's no placement that puts a query's buzz next to every
prefix that needs it. The blend happens in the app anyway; the speed win comes from
buzz being on one node, so candidate reads are a single multi-get.)

**No periodic re-warm — just TTL + a recency-aware miss.** We nearly built a
background job to re-rank hot prefixes every few minutes, then realized the re-warm
and the cache-miss recompute are the *same* computation (DB counts + Redis buzz →
blend → rank → cache). So we just make the miss path recency-aware and let the
cache's normal TTL drive refreshes: when a prefix's entry expires, the next request
rebuilds it with current buzz. Less machinery. A periodic re-warm is still
available later purely as a latency optimization, and startup warming still helps
cold boot.

**Absolute TTL, on purpose.** Cache entries expire a fixed time after they're
*written*, no matter how often they're read. We deliberately did *not* use
sliding/refresh-on-read TTL — that would mean the hottest prefixes never expire, so
their rankings never rebuild, so their trending never updates. Absolute TTL
guarantees every prefix rebuilds on a fixed cadence, which is exactly what makes
trending refresh. It also gives a clean guarantee: max staleness = the TTL, always.

**Half-life ≫ cache TTL.** The cache *samples* buzz once per rebuild (every TTL).
For a trend to be caught and shown, its buzz has to still be elevated at the next
rebuild — so the buzz half-life must be comfortably longer than the cache TTL, or a
spike can rise and die between two rebuilds and never appear. The ordering we want:

    decay tick   ≪   cache TTL   ≪   half-life
     (seconds)       (sec–min)        (hours)

Two separate clocks, don't conflate them: the **cache TTL** is how fast we pick up a
trend (= freshness); the **half-life** is how long a trend lingers.

## The flow

    /search   → batch writer (counts → DB)  +  bump buzz (→ Redis sorted set)
    decay tick (small background job) → leak all buzz, drop the tiny ones
    /suggest  → cache hit  → return
              → cache miss → DB candidates + counts  +  Redis buzz
                           → blend log(1+count) + w·log(1+buzz) → rank → cache (TTL)
    /trending → top of the Redis sorted set (free leaderboard, for the UI section)

Three clean stores, each the right tool: **counts** (DB, durable), **buzz**
(Redis, ephemeral), **rankings** (suggestion cache, derived from the two).

## Starting knobs (all config, all tunable)

- cache TTL ≈ 60s — trend pickup speed / max staleness
- buzz half-life ≈ a few hours — how long trends linger
- decay tick ≈ 60s
- `w` — recency weight (both terms log-scaled, so it's traffic-independent); default 2
- candidate-pool size — the boost dial

## What we punted on

- Catching a truly viral *zero-history* query within seconds — needs "dominate"
  plus a separate recent-candidate index. We don't need it: real trends build count
  and surface through boost.
- Sharding buzz / shared decay across multiple workers — one node is plenty at our
  scale.
- Durability of buzz — it's ephemeral by design.

## Consistency

Eventual, and bounded: a search shows up in the rankings within one cache TTL of the
affected prefix being requested; trending staleness is never worse than the TTL.
That's the trade we accept for cached-read latency, and it's fine — trending means
"hot in the last few minutes," not real-time.
