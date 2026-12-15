from fastapi.testclient import TestClient
from adaptive_router.main import app
from adaptive_router.learn import Learn, LearnUnavailable


def test_index_search():
    with TestClient(app) as client:
        assert client.get("/health").json()["indexed_entries"] > 100
        payload = client.post("/v1/search", json={"query":"upload_blob", "user_id":"public"}).json()
        assert payload["decision"]["route"] == "RAG"
        assert 0 < len(payload["results"]) <= 10
        assert all(hit["url"].startswith("https://learn.microsoft.com/") for hit in payload["results"])


def test_hybrid_preserves_local_results_on_outage(monkeypatch):
    async def unavailable(self, query, sources, user_id):
        assert sources == ["microsoft-learn"]
        raise LearnUnavailable
    monkeypatch.setattr(Learn, "search", unavailable)
    with TestClient(app) as client:
        payload = client.post("/v1/search", json={"query":"Python BlobClient and latest service limits", "user_id":"public"}).json()
        assert payload["decision"]["route"] == "HYBRID"
        assert payload["results"] and payload["warnings"]


def test_search_serves_top5_hybrid_rerank_with_score_provenance():
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["retrieval"]["dense_ready"] and health["retrieval"]["strategy"] == "hybrid_rerank"
        payload = client.post("/v1/search", json={"query": "Take a read-only point-in-time copy of a blob", "user_id": "public"}).json()
        titles = [h["title"] for h in payload["results"]]
        assert len(titles) == 5 and "BlobClient.create_snapshot" in titles[:2]
        top = payload["results"][0]
        assert top["retrieval_method"] == "hybrid_rerank" and "rerank_score" in top["metadata"] and "rrf" in top["metadata"]


def test_api_survives_vector_index_outage(monkeypatch):
    from adaptive_router.main import retrieval_cache, retriever
    retrieval_cache.invalidate()  # a cached clean result would (correctly) be served instead; this test is about a cold query during an outage
    with TestClient(app) as client:
        monkeypatch.setattr(retriever, "dense_ready", False)
        payload = client.post("/v1/search", json={"query": "upload_blob", "user_id": "public"}).json()
        assert payload["results"] and any("vector index unavailable" in w for w in payload["warnings"])


def test_livez_and_readyz():
    from adaptive_router.main import app as application
    with TestClient(application) as client:
        assert client.get("/livez").json() == {"status": "alive"}
        ready = client.get("/readyz")
        assert ready.status_code == 200 and ready.json()["indexed_entries"] > 100
        assert client.get("/health").json()["status"] == "ok"  # unchanged


def test_readyz_is_503_until_the_index_is_loaded(monkeypatch):
    from adaptive_router import main
    with TestClient(main.app) as client:
        monkeypatch.setattr(main.app.state, "retrieval", None)
        r = client.get("/readyz")
        assert r.status_code == 503 and "loading" in r.json()["detail"]
        assert client.get("/livez").status_code == 200  # alive but not ready: the point of having two probes
