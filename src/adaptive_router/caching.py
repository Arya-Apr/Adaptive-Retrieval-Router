"""Redis caching for the retrieval and gating layers.

Invalidation rule: **the cache key contains the identity of whatever produced the value**, so a stale entry can never be served.
  retrieval key = namespace : ret : v1 : <index id> : <reranker> : <strategy> : <k> : <pool> : <rrf k> : hash(query)
      <index id> is a content hash of (embedding model + every indexed document): a new SDK version, or a new embedder, changes it.
  gate key      = namespace : gate : v1 : <gate id> : hash(query)
      <gate id> hashes the fine-tuned adapter (config + weights file size/mtime) and the prompted gate's model name and prompt.
Entries under an old identity are therefore unreachable, and `purge_except` deletes them to reclaim memory (run on startup/rebuild).
`invalidate` is the explicit big hammer (admin endpoint). A TTL bounds anything that slips through. Only complete, non-degraded results
are cached, so an outage is never pinned into the cache. Every Redis failure is swallowed and counted: the cache fails open.
"""
import hashlib
import json
from collections import Counter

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


class _Base:
    def __init__(self, client, namespace: str = "atlas", stats: Stats | None = None):
        self.client, self.ns, self.stats = client, namespace, stats or Stats()

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def key(self, layer: str, *parts: str) -> str:
        return ":".join([self.ns, layer, VERSION, *parts])

    def _count(self, layer: str, kind: str) -> None:
        self.stats.counts[f"{layer}.{kind}"] += 1


class SyncCache(_Base):
    """Used by the retriever, which runs in a worker thread."""

    def get(self, layer: str, key: str) -> dict | None:
        if not self.client:
            return None
        try:
            raw = self.client.get(key)
        except RedisError:
            self._count(layer, "error")
            return None
        self._count(layer, "hit" if raw else "miss")
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            self._count(layer, "error")
            return None

    def set(self, layer: str, key: str, value: dict, ttl: int) -> None:
        if self.client:
            try:
                self.client.set(key, json.dumps(value), ex=ttl)
            except (RedisError, TypeError):
                self._count(layer, "error")

    def invalidate(self, layer: str | None = None, keep_prefix: str | None = None) -> int:
        """Delete every key of a layer (or of the whole namespace), except those starting with `keep_prefix`."""
        if not self.client:
            return 0
        pattern = f"{self.ns}:{layer}:{VERSION}:*" if layer else f"{self.ns}:*"
        removed = 0
        try:
            for k in self.client.scan_iter(match=pattern, count=500):
                name = k.decode() if isinstance(k, bytes) else k
                if keep_prefix and name.startswith(keep_prefix):
                    continue
                removed += self.client.delete(k)
        except RedisError:
            self._count(layer or "all", "error")
        return removed


class AsyncCache(_Base):
    """Used by the gate, which runs on the event loop."""

    async def get(self, layer: str, key: str) -> dict | None:
        if not self.client:
            return None
        try:
            raw = await self.client.get(key)
        except RedisError:
            self._count(layer, "error")
            return None
        self._count(layer, "hit" if raw else "miss")
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            self._count(layer, "error")
            return None

    async def set(self, layer: str, key: str, value: dict, ttl: int) -> None:
        if self.client:
            try:
                await self.client.set(key, json.dumps(value), ex=ttl)
            except (RedisError, TypeError):
                self._count(layer, "error")

    async def invalidate(self, layer: str | None = None, keep_prefix: str | None = None) -> int:
        if not self.client:
            return 0
        pattern = f"{self.ns}:{layer}:{VERSION}:*" if layer else f"{self.ns}:*"
        removed = 0
        try:
            async for k in self.client.scan_iter(match=pattern, count=500):
                name = k.decode() if isinstance(k, bytes) else k
                if keep_prefix and name.startswith(keep_prefix):
                    continue
                removed += await self.client.delete(k)
        except RedisError:
            self._count(layer or "all", "error")
        return removed
