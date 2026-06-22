"""A recency store backed by a single Redis sorted set.

The sorted set maps query -> buzz, kept ordered by score, which gives us the three
operations directly: ZINCRBY (bump), ZMSCORE (read many), and ZREVRANGE (the
leaderboard). Decay is the one thing Redis has no single command for -- there is
no "multiply every score" -- so we run a small Lua script that rescales every
member and drops the ones that have leaked below `min_score`. Lua runs atomically
on the server, so a concurrent bump cannot interleave with a half-finished
rescale.

This store is intentionally a single node (not on the consistent-hash ring): buzz
is small (only the currently-active queries) and its leaderboard/decay want one
place to look, so sharding it would cost more than it saves.
"""

import redis

from backend.recency.base import RecencyStore

# Rescale every member's score and evict the ones that have decayed below the
# floor. KEYS[1] = the sorted set; ARGV[1] = decay factor; ARGV[2] = min score.
_DECAY_LUA = """
local members = redis.call('ZRANGE', KEYS[1], 0, -1, 'WITHSCORES')
for i = 1, #members, 2 do
    local member = members[i]
    local score = tonumber(members[i + 1]) * tonumber(ARGV[1])
    if score < tonumber(ARGV[2]) then
        redis.call('ZREM', KEYS[1], member)
    else
        redis.call('ZADD', KEYS[1], score, member)
    end
end
"""


class RedisRecencyStore(RecencyStore):
    def __init__(
        self,
        host: str,
        port: int,
        decay_factor: float,
        min_score: float = 0.01,
        key: str = "buzz",
    ):
        self._client = redis.Redis(host=host, port=port, decode_responses=True)
        self._decay_factor = decay_factor
        self._min_score = min_score
        self._key = key
        self._decay_script = self._client.register_script(_DECAY_LUA)

    def bump(self, query: str, amount: float = 1.0) -> None:
        self._client.zincrby(self._key, amount, query)

    def scores(self, queries: list[str]) -> dict[str, float]:
        if not queries:
            return {}
        raw_scores = self._client.zmscore(self._key, queries)  # aligned with `queries`
        return {
            query: float(score) if score is not None else 0.0
            for query, score in zip(queries, raw_scores)
        }

    def top(self, n: int) -> list[tuple[str, float]]:
        pairs = self._client.zrevrange(self._key, 0, n - 1, withscores=True)
        return [(member, float(score)) for member, score in pairs]

    def decay(self) -> None:
        self._decay_script(keys=[self._key], args=[self._decay_factor, self._min_score])
