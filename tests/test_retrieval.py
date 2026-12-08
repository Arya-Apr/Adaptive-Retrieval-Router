import json
from pathlib import Path

import numpy as np
import pytest

from adaptive_router.catalog import Catalog
from adaptive_router.retrieval import STRATEGIES, HybridRetriever
from adaptive_router.retrieval.vector_store import Doc, VectorStore, fingerprint


class FakeEmbedder:
    """Deterministic bag-of-words embedder: no model download, similar words give similar vectors."""
    model_name = "fake-v1"

    def _vec(self, text):
        v = np.zeros(64)
        for w in text.lower().split():
            v[hash(w) % 64] += 1
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_documents(self, texts):
        return np.stack([self._vec(t) for t in texts])

    def embed_query(self, q):
        return self._vec(q)


class FakeReranker:
    model_name = "fake-rerank"
    fail = False

    def score(self, query, docs):
        if self.fail:
            raise RuntimeError("boom")
        return [float(sum(w in d.lower() for w in query.lower().split())) for d in docs]


@pytest.fixture(scope="module")
def catalog(tmp_path_factory):
    c = Catalog(tmp_path_factory.mktemp("sqlite") / "azure.sqlite3")
    c.build()
    return c


@pytest.fixture
def retriever(catalog, tmp_path):
    r = HybridRetriever(catalog, embedder=FakeEmbedder(), reranker=FakeReranker(), store=VectorStore("", str(tmp_path / "q"), "t"))
    assert r.build()["dense_ready"]
    yield r
    r.close()


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_every_strategy_returns_ranked_cited_results(retriever, strategy):
    out = retriever.retrieve("upload a blob", strategy, k=5)
    assert out.effective == strategy and not out.degraded
    assert 0 < len(out.hits) <= 5
    assert [h.score for h in out.hits] == sorted((h.score for h in out.hits), reverse=True)
    assert all(h.url.startswith("https://learn.microsoft.com/") for h in out.hits)
    assert len({h.document_id for h in out.hits}) == len(out.hits)
    assert out.timings_ms["total"] >= 0


def test_hybrid_candidates_come_from_both_retrievers(retriever):
    hit = retriever.retrieve("upload a blob", "hybrid", k=20).hits[0]
    assert "rrf" in hit.metadata and ("bm25_rank" in hit.metadata or "dense_rank" in hit.metadata)


def test_unknown_strategy_is_rejected(retriever):
    with pytest.raises(ValueError):
        retriever.retrieve("x", "magic")


def test_reranker_failure_degrades_to_hybrid_not_error(retriever):
    retriever.reranker.fail = True
    out = retriever.retrieve("upload a blob", "hybrid_rerank")
    assert out.effective == "hybrid" and out.hits and "reranker failed" in out.degraded[0]


def test_dense_unavailable_degrades_to_bm25(catalog):
    class Broken(VectorStore):
        def __init__(self): self.collection = None
        def ensure_index(self, *a, **k): raise OSError("storage locked")
        def close(self): pass
    r = HybridRetriever(catalog, embedder=FakeEmbedder(), reranker=FakeReranker(), store=Broken())
    info = r.build()
    assert not info["dense_ready"] and "storage locked" in info["error"]
    out = r.retrieve("upload a blob", "hybrid_rerank")
    assert out.effective == "bm25" and out.hits and out.degraded


def test_index_is_reused_and_invalidated_by_content(tmp_path):
    docs = [Doc("u1", "A.x", "alpha beta", "p", "1", "A x"), Doc("u2", "A.y", "gamma delta", "p", "1", "A y")]
    store, emb = VectorStore("", str(tmp_path / "q"), "c"), FakeEmbedder()
    name1, rebuilt1 = store.ensure_index(emb.model_name, docs, emb.embed_documents)
    name2, rebuilt2 = store.ensure_index(emb.model_name, docs, emb.embed_documents)
    assert rebuilt1 and not rebuilt2 and name1 == name2 and store.count() == 2
    changed = [docs[0], Doc("u2", "A.y", "gamma CHANGED", "p", "1", "A y")]
    name3, rebuilt3 = store.ensure_index(emb.model_name, changed, emb.embed_documents)
    assert rebuilt3 and name3 != name1
    assert [c.name for c in store.client.get_collections().collections] == [name3]  # superseded collection dropped
    assert fingerprint("m1", docs) != fingerprint("m2", docs)
    store.close()


def test_expanded_eval_set_is_well_formed():
    cases = json.loads((Path(__file__).parents[1] / "evaluation" / "retrieval_cases.json").read_text())
    symbols = {s for s, *_ in __import__("adaptive_router.catalog", fromlist=["entries"]).entries()}
    assert len(cases) >= 100 and len({c["query"] for c in cases}) == len(cases)
    assert all(c["targets"] and set(c["targets"]) <= symbols for c in cases)
    assert {c["split"] for c in cases} == {"train", "val", "test"}
