"""Swappable retrieval strategies over the installed-SDK reference.

    bm25            SQLite FTS5 only (the original Atlas path)
    dense           Qdrant nearest-neighbour search over sentence embeddings only
    hybrid          BM25 + dense candidates merged with reciprocal rank fusion
    hybrid_rerank   hybrid's top-`pool` re-scored by a cross-encoder

Every stage is timed, and every stage that can fail degrades to the next-best strategy instead of failing the request.
"""
import asyncio
import logging
import time
from dataclasses import dataclass, field

from ..catalog import Catalog
from ..config import settings
from ..models import SearchResult
from .embedder import Embedder
from .fusion import rrf
from .reranker import Reranker
from .vector_store import Doc, VectorStore, fingerprint
from ..caching import SyncCache, query_hash

log = logging.getLogger(__name__)
STRATEGIES = ("bm25", "dense", "hybrid", "hybrid_rerank")


@dataclass
class Retrieval:
    hits: list[SearchResult]
    strategy: str  # the strategy that was *requested*
    effective: str  # the strategy that actually produced the ranking (differs when degraded)
    timings_ms: dict[str, float] = field(default_factory=dict)
    degraded: list[str] = field(default_factory=list)
    cached: bool = False


class HybridRetriever:
    """Implements the same `search(query, sources, user_id)` contract the workflow already uses for RAG."""

    def __init__(self, catalog: Catalog, *, embedder: Embedder | None = None, store: VectorStore | None = None,
                 reranker: Reranker | None = None, strategy: str | None = None, pool: int | None = None,
                 top_k: int | None = None, rrf_k: int = 60, cache: SyncCache | None = None):
        self.catalog = catalog
        self.embedder = embedder or Embedder(settings.embedding_model)
        self.reranker = reranker or Reranker(settings.reranker_model)
        self._store = store
        self.strategy = strategy or settings.retrieval_strategy
        self.pool = pool or settings.retrieval_pool
        self.top_k = top_k or settings.retrieval_top_k
        self.rrf_k = rrf_k
        self.docs: dict[str, Doc] = {}
        self.dense_ready = False
        self.build_error: str | None = None
        self.cache = cache
        self.index_id = ""  # content hash of (embedding model + corpus): the cache-invalidation identity

    @property
    def store(self) -> VectorStore:
        if self._store is None:
            self._store = VectorStore(settings.qdrant_url, settings.qdrant_path, settings.qdrant_collection)
        return self._store

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def build(self) -> dict:
        """(Re)load documents from the catalog and make the vector index current. Never raises: on failure the
        retriever stays usable as BM25-only and records why."""
        self.docs = {url: Doc(url, sym, body, pkg, rel, nt) for sym, body, url, pkg, rel, nt in self.catalog.documents()}
        info = {"documents": len(self.docs), "dense_ready": False}
        self.index_id = fingerprint(self.embedder.model_name, list(self.docs.values()))[:16]
        if self.cache and self.cache.enabled:  # entries cached under any other index identity are unreachable; reclaim them
            info["cache_purged"] = self.cache.invalidate("ret", keep_prefix=self.cache.key("ret", self.index_id))
        try:
            t = time.perf_counter()
            name, rebuilt = self.store.ensure_index(self.embedder.model_name, list(self.docs.values()), self.embedder.embed_documents)
            self.dense_ready, self.build_error = True, None
            info.update(dense_ready=True, collection=name, rebuilt=rebuilt, seconds=round(time.perf_counter() - t, 2))
        except Exception as exc:  # model download blocked, storage locked by another process, server down, ...
            self.dense_ready, self.build_error = False, f"{type(exc).__name__}: {exc}"
            log.warning("dense index unavailable, serving BM25 only: %s", self.build_error)
            info["error"] = self.build_error
        return info

    def close(self) -> None:
        if self._store is not None:
            self._store.close()
            self._store = None
        self.dense_ready = False

    # ---- retrieval -------------------------------------------------------------------------------------------
    def _bm25(self, query: str, limit: int) -> list[str]:
        return [h.document_id for h in self.catalog.lookup(query, limit)]

    def retrieve(self, query: str, strategy: str | None = None, k: int | None = None) -> Retrieval:
        """Read-through cache around `_retrieve`. Degraded answers are never cached."""
        strategy = strategy or self.strategy
        if strategy not in STRATEGIES:
            raise ValueError(f"unknown retrieval strategy {strategy!r}; expected one of {STRATEGIES}")
        k = k or self.top_k
        if not (self.cache and self.cache.enabled and self.index_id):
            return self._retrieve(query, strategy, k)
        key = self.cache.key("ret", self.index_id, self.reranker.model_name, strategy, str(k), str(self.pool), str(self.rrf_k), query_hash(query))
        started = time.perf_counter()
        hit = self.cache.get("retrieval", key)
        if hit:
            ms = round((time.perf_counter() - started) * 1000, 2)
            return Retrieval([SearchResult(**h) for h in hit["hits"]], strategy, hit["effective"], {"cache": ms, "total": ms}, [], True)
        out = self._retrieve(query, strategy, k)
        if not out.degraded:
            self.cache.set("retrieval", key, {"hits": [h.model_dump() for h in out.hits], "effective": out.effective}, settings.cache_retrieval_ttl_s)
        return out

    def _retrieve(self, query: str, strategy: str, k: int) -> Retrieval:
        out = Retrieval([], strategy, strategy)
        t = out.timings_ms
        extras: dict[str, dict] = {}
        pool = max(self.pool, k)

        def lap(name: str, since: float) -> float:
            t[name] = round((time.perf_counter() - since) * 1000, 2)
            return time.perf_counter()

        needs_dense = strategy != "bm25"
        if needs_dense and not self.dense_ready:
            out.degraded.append(f"vector index unavailable ({self.build_error or 'not built'}); using BM25")
            strategy = "bm25"

        now = time.perf_counter()
        bm25_ids = self._bm25(query, pool if strategy != "bm25" else k)
        now = lap("bm25", now)
        dense: list[tuple[str, float]] = []
        if strategy != "bm25":
            try:
                qvec = self.embedder.embed_query(query)
                now = lap("embed", now)
                dense = self.store.search(qvec, pool)
                now = lap("vector_search", now)
            except Exception as exc:
                out.degraded.append(f"dense retrieval failed ({type(exc).__name__}); using BM25")
                log.warning("dense retrieval failed: %s", exc)
                strategy, dense = "bm25", []
        dense_ids = [d for d, _ in dense]
        for r, (d, sim) in enumerate(dense, 1):
            extras.setdefault(d, {}).update(dense_rank=r, dense_score=round(sim, 4))
        for r, d in enumerate(bm25_ids, 1):
            extras.setdefault(d, {})["bm25_rank"] = r

        if strategy == "bm25":
            ranked = bm25_ids
        elif strategy == "dense":
            ranked = dense_ids
        else:
            fused = rrf([bm25_ids, dense_ids], self.rrf_k)
            now = lap("fuse", now)
            for d, s in fused:
                extras[d]["rrf"] = round(s, 5)
            ranked = [d for d, _ in fused][:pool]
            if strategy == "hybrid_rerank":
                try:
                    scores = self.reranker.score(query, [f"{self.docs[d].symbol}. {self.docs[d].body}" for d in ranked])
                    now = lap("rerank", now)
                    for d, s in zip(ranked, scores):
                        extras[d]["rerank_score"] = round(s, 4)
                    ranked = [d for d, _ in sorted(zip(ranked, scores), key=lambda p: -p[1])]
                except Exception as exc:
                    out.degraded.append(f"reranker failed ({type(exc).__name__}); using hybrid order")
                    log.warning("rerank failed: %s", exc)
                    strategy = "hybrid"
        out.effective = strategy
        out.hits = [self._result(d, rank, strategy, extras.get(d, {})) for rank, d in enumerate(ranked[:k], 1)]
        t["total"] = round(sum(t.values()), 2)
        return out

    def _result(self, doc_id: str, rank: int, strategy: str, extra: dict) -> SearchResult:
        d = self.docs[doc_id]
        snippet = " ".join(d.body.split())
        # `score` stays 1/rank: services.merge_top_ten interleaves sources by it, and this keeps that contract.
        # The model-specific scores that justify the ordering live in metadata.
        return SearchResult(document_id=d.id, title=d.symbol, url=d.id, source="azure-sdk",
                            snippet=snippet[:300] + (" …" if len(snippet) > 300 else ""), score=1 / rank,
                            retrieval_method=strategy,
                            metadata={"package": d.package, "version": d.version, **extra})

    async def search(self, query: str, sources: list[str], user_id: str) -> list[SearchResult]:
        if "azure-sdk" not in sources:
            return []
        result = await asyncio.to_thread(self.retrieve, query)
        if result.degraded:
            for hit in result.hits:
                hit.metadata["degraded"] = result.degraded
        return result.hits
