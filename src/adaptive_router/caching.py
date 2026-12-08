"""Two-tier caching for retrieval, gating, Microsoft Learn calls and whole answers.

    request -> L1 (in-process LRU+TTL, microseconds, per worker) -> L2 (Redis, shared across workers, ~0.3 ms) -> compute

Invalidation rule: **the cache key contains the identity of whatever produced the value**, so a stale entry can never be served.
  retrieval key = ns : ret : v1 : <index id> : <reranker> : <strategy> : <k> : <pool> : <rrf k> : hash(query)
      <index id> is a content hash of (embedding model + every indexed document): a new SDK version or embedder changes it.
  gate key      = ns : gate : v1 : <gate id> : hash(query)             (adapter weights, or prompted model + prompt)
  answer key    = ns : answer : v1 : <pipeline id> : hash(query)       (index + gate + models + prompts + NLP version + fast path)
  learn key     = ns : learn : v1 : search|page : hash(query | url)    (time-bounded by TTL: the docs are external)
Entries under an old identity are unreachable, and `invalidate(keep_prefix=...)` reclaims them. A TTL bounds anything else. Only complete,
non-degraded results are cached, so an outage is never pinned into the cache.

Speed and failure behaviour:
  * L1 means caching works with no Redis at all, and a hit never touches the network.
  * Redis failures are swallowed and counted (fail open), and a circuit breaker stops calling a dead Redis for a few seconds so a
    broken cache can never add its own timeout to every request.
  * `AnswerCache.fetch` does single-flight: identical concurrent questions share one computation instead of queueing duplicate model calls.
"""
import asyncio
import hashlib
import json
import threading
import time
from collections import Counter, OrderedDict

from redis.exceptions import RedisError

VERSION = "v1"


def query_hash(query: str) -> str:
    return hashlib.sha256(" ".join(query.lower().split()).encode()).hexdigest()[:32]


class Stats:
    def __init__(self):
        self.counts: Counter = Counter()

    def as_dict(self) -> dict:
        out: dict = {}
        for key, n in self.counts.items():
            layer, kind = key.split(".")
            out.setdefault(layer, {})[kind] = n
        for layer, c in out.items():
            looks = c.get("hit", 0) + c.get("miss", 0)
            c["hit_rate"] = round(c.get("hit", 0) / looks, 3) if looks else None
        return out


class LocalCache:
    """Thread-safe in-process LRU with per-entry TTL. Stores Python values as they are: callers must treat them as read-only."""

    def __init__(self, max_items: int = 2048, ttl: float = 300.0, clock=time.monotonic):
        self.max_items, self.ttl, self.clock = max_items, ttl, clock
        self._data: OrderedDict[str, tuple[float, object]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: str):
        with self._lock:
            item = self._data.get(key)
            if item is None:
                return None
            if item[0] <= self.clock():
                del self._data[key]
                return None
            self._data.move_to_end(key)
            return item[1]

    def set(self, key: str, value, ttl: float | None = None) -> None:
        with self._lock:
            self._data[key] = (self.clock() + min(ttl, self.ttl) if ttl else self.clock() + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_items:
                self._data.popitem(last=False)

    def delete_matching(self, prefix: str, keep_prefix: str | None = None) -> int:
        with self._lock:
            doomed = [k for k in self._data if k.startswith(prefix) and not (keep_prefix and k.startswith(keep_prefix))]
            for k in doomed:
                del self._data[k]
            return len(doomed)

    def __len__(self) -> int:
        return len(self._data)


class _Base:
    FAILS_TO_OPEN, COOLDOWN_S = 3, 15.0

    def __init__(self, client, namespace: str = "atlas", stats: Stats | None = None, local: LocalCache | None = None, clock=time.monotonic):
        self.client, self.ns, self.stats, self.local, self.clock = client, namespace, stats or Stats(), local, clock
        self._fails, self._open_until = 0, 0.0

    @property
    def enabled(self) -> bool:
        return self.client is not None or self.local is not None

    def key(self, layer: str, *parts: str) -> str:
        return ":".join([self.ns, layer, VERSION, *parts])

    def _count(self, layer: str, kind: str) -> None:
        self.stats.counts[f"{layer}.{kind}"] += 1

    # circuit breaker: after FAILS_TO_OPEN consecutive Redis errors, skip Redis for COOLDOWN_S (L1 keeps working), then probe again
    def _redis_ok(self) -> bool:
        return self.client is not None and self.clock() >= self._open_until

    def _failed(self, layer: str) -> None:
        self._count(layer, "error")
        self._fails += 1
        if self._fails >= self.FAILS_TO_OPEN:
            self._open_until, self._fails = self.clock() + self.COOLDOWN_S, 0
            self._count(layer, "breaker_open")

    def _succeeded(self) -> None:
        self._fails = 0

    def _l1_get(self, layer: str, key: str):
        if self.local is not None and (hit := self.local.get(key)) is not None:
            self._count(layer, "hit")
            self._count(layer, "l1_hit")
            return hit
        return None

    def _l1_set(self, key: str, value: dict, ttl: int) -> None:
        if self.local is not None:
            self.local.set(key, value, ttl)

    def _decode(self, layer: str, raw, key: str):
        if not raw:
            self._count(layer, "miss")
            return None
        try:
            value = json.loads(raw)
        except ValueError:
            self._count(layer, "error")
            return None
        self._count(layer, "hit")
        self._l1_set(key, value, 300)  # promote: the next hit is served from memory
        return value

    def _pattern(self, layer: str | None) -> str:
        return f"{self.ns}:{layer}:{VERSION}:" if layer else f"{self.ns}:"


class SyncCache(_Base):
    """Used by the retriever, which runs in a worker thread."""

    def get(self, layer: str, key: str) -> dict | None:
        if (hit := self._l1_get(layer, key)) is not None:
            return hit
        if not self._redis_ok():
            self._count(layer, "miss")
            return None
        try:
            raw = self.client.get(key)
        except RedisError:
            self._failed(layer)
            return None
        self._succeeded()
        return self._decode(layer, raw, key)

    def set(self, layer: str, key: str, value: dict, ttl: int) -> None:
        self._l1_set(key, value, ttl)
        if self._redis_ok():
            try:
                self.client.set(key, json.dumps(value), ex=ttl)
                self._succeeded()
            except (RedisError, TypeError):
                self._failed(layer)

    def invalidate(self, layer: str | None = None, keep_prefix: str | None = None) -> int:
        """Delete every key of a layer (or of the whole namespace), except those starting with `keep_prefix`."""
        removed = self.local.delete_matching(self._pattern(layer), keep_prefix) if self.local is not None else 0
        if not self.client:
            return removed
        redis_removed = 0
        try:
            for k in self.client.scan_iter(match=self._pattern(layer) + "*", count=500):
                name = k.decode() if isinstance(k, bytes) else k
                if keep_prefix and name.startswith(keep_prefix):
                    continue
                redis_removed += self.client.delete(k)
        except RedisError:
            self._count(layer or "all", "error")
        return max(removed, redis_removed)


class AsyncCache(_Base):
    """Used by the gate, the answer cache and the Learn adapter, which run on the event loop."""

    async def get(self, layer: str, key: str) -> dict | None:
        if (hit := self._l1_get(layer, key)) is not None:
            return hit
        if not self._redis_ok():
            self._count(layer, "miss")
            return None
        try:
            raw = await self.client.get(key)
        except RedisError:
            self._failed(layer)
            return None
        self._succeeded()
        return self._decode(layer, raw, key)

    async def set(self, layer: str, key: str, value: dict, ttl: int) -> None:
        self._l1_set(key, value, ttl)
        if self._redis_ok():
            try:
                await self.client.set(key, json.dumps(value), ex=ttl)
                self._succeeded()
            except (RedisError, TypeError):
                self._failed(layer)

    async def invalidate(self, layer: str | None = None, keep_prefix: str | None = None) -> int:
        removed = self.local.delete_matching(self._pattern(layer), keep_prefix) if self.local is not None else 0
        if not self.client:
            return removed
        redis_removed = 0
        try:
            async for k in self.client.scan_iter(match=self._pattern(layer) + "*", count=500):
                name = k.decode() if isinstance(k, bytes) else k
                if keep_prefix and name.startswith(keep_prefix):
                    continue
                redis_removed += await self.client.delete(k)
        except RedisError:
            self._count(layer or "all", "error")
        return max(removed, redis_removed)


class AnswerCache:
    """Whole-answer cache with single-flight. `compute()` must return (value_dict, ttl_seconds_or_None); None means do not cache."""

    def __init__(self, cache: AsyncCache):
        self.cache = cache
        self.inflight: dict[str, asyncio.Future] = {}

    @property
    def enabled(self) -> bool:
        return self.cache.enabled

    async def fetch(self, key: str, compute):
        """-> (value, how, age_seconds) where how is "hit", "shared" (joined an identical in-flight request) or "computed"."""
        hit = await self.cache.get("answer", key)
        if hit is not None:
            return hit["value"], "hit", max(0.0, time.time() - hit["at"])
        task, how = self.inflight.get(key), "shared"
        if task is None:
            task, how = asyncio.ensure_future(self._run(key, compute)), "computed"
            self.inflight[key] = task
            task.add_done_callback(lambda _t, k=key: self.inflight.pop(k, None))
        # shield: if one waiting client disconnects (is cancelled), the shared computation continues for the others
        return await asyncio.shield(task), how, 0.0

    async def _run(self, key: str, compute):
        value, ttl = await compute()
        if ttl:
            await self.cache.set("answer", key, {"value": value, "at": time.time()}, ttl)
        return value
