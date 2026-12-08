import json
import uuid

import fakeredis
import fakeredis.aioredis
import pytest
import redis
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from adaptive_router.agents.experts import LiveDocsExpert, SDKExpert, SynthesisExpert
from adaptive_router.agents.gating import Gate
from adaptive_router.agents.llm import DownLLM, LLMUnavailable, OllamaLLM
from adaptive_router.agents.orchestrator import Orchestrator
from adaptive_router.caching import AsyncCache, Stats, SyncCache, query_hash
from adaptive_router.catalog import Catalog
from adaptive_router.main import app
from adaptive_router.retrieval import HybridRetriever
from adaptive_router.retrieval.vector_store import VectorStore
from adaptive_router.tracing import TraceStore, build_trace
from helpers import FakeEmbedder, FakeLearn, FakeReranker, ScriptedLLM, say


def make_retriever(root, cache, embedder=None):
    catalog = Catalog(root / "azure.sqlite3")
    catalog.build()
    r = HybridRetriever(catalog, embedder=embedder or FakeEmbedder(), reranker=FakeReranker(),
                        store=VectorStore("", str(root / f"q{uuid.uuid4().hex[:6]}"), "t"), strategy="hybrid", cache=cache)
    assert r.build()["dense_ready"]
    return r


def redis_available():
    try:
        return redis.Redis(socket_connect_timeout=.3).ping()
    except Exception:
        return False


@pytest.fixture(params=["fakeredis", "real"])
def sync_client(request):
    if request.param == "fakeredis":
        yield fakeredis.FakeRedis()
        return
    if not redis_available():
        pytest.skip("no Redis server on localhost:6379")
    client = redis.Redis()
    yield client


@pytest.fixture
def cache(sync_client):
    c = SyncCache(sync_client, f"test-{uuid.uuid4().hex[:8]}", Stats())
    yield c
    c.invalidate()  # remove only this test's namespace


# ---- retrieval cache ---------------------------------------------------------------------------------------------------
def test_retrieval_is_served_from_cache_on_the_second_call(tmp_path, cache):
    r = make_retriever(tmp_path, cache)
    first = r.retrieve("upload a blob", k=5)
    second = r.retrieve("  Upload  A BLOB ", k=5)  # query normalisation: case and whitespace do not change the key
    assert not first.cached and second.cached
    assert [h.title for h in first.hits] == [h.title for h in second.hits]
    assert first.hits[0].metadata == second.hits[0].metadata
    assert cache.stats.as_dict()["retrieval"]["hit"] == 1 and cache.stats.as_dict()["retrieval"]["miss"] == 1
    r.close()


def test_cache_key_separates_strategy_and_k(tmp_path, cache):
    r = make_retriever(tmp_path, cache)
    r.retrieve("upload a blob", "hybrid", 5)
    assert not r.retrieve("upload a blob", "bm25", 5).cached
    assert not r.retrieve("upload a blob", "hybrid", 3).cached
    assert r.retrieve("upload a blob", "hybrid", 5).cached
    r.close()


def test_changing_the_corpus_or_embedder_invalidates_by_construction_and_purges(tmp_path, cache):
    r1 = make_retriever(tmp_path, cache)
    r1.retrieve("upload a blob", k=5)
    old_keys = cache.client.keys(f"{cache.ns}:ret:*")
    assert old_keys
    class OtherEmbedder(FakeEmbedder):
        model_name = "fake-v2"  # a different embedding model => a different index id
    r2 = make_retriever(tmp_path, cache, OtherEmbedder())
    assert r2.index_id != r1.index_id
    assert not cache.client.keys(f"{cache.ns}:ret:*")  # build() reclaimed everything cached under the old identity
    assert not r2.retrieve("upload a blob", k=5).cached  # and even without the purge the old entry was unreachable
    r1.close(); r2.close()


def test_degraded_results_are_never_cached(tmp_path, cache):
    r = make_retriever(tmp_path, cache)
    r.reranker.fail = True
    r.strategy = "hybrid_rerank"
    out = r.retrieve("upload a blob", "hybrid_rerank", 5)
    assert out.degraded and not out.cached
    assert not cache.client.keys(f"{cache.ns}:ret:*")
    r.reranker.fail = False
    assert not r.retrieve("upload a blob", "hybrid_rerank", 5).degraded
    r.close()


def test_retrieval_fails_open_when_redis_is_down(tmp_path):
    class Down:
        def get(self, *a, **k): raise RedisConnectionError("down")
        set = scan_iter = delete = get
    cache = SyncCache(Down(), "x", Stats())
    r = make_retriever(tmp_path, cache)
    assert r.retrieve("upload a blob", k=5).hits  # answered from the index, no exception
    assert cache.stats.as_dict()["retrieval"]["error"] >= 1
    r.close()


# ---- gate cache --------------------------------------------------------------------------------------------------------
class CountingScorer:
    def __init__(self, ident="v1"):
        self.calls, self.ident = 0, ident

    def score(self, query):
        self.calls += 1
        return {"sdk": .9, "live": .1, "synthesis": 0.0}

    def identity(self):
        return self.ident


@pytest.fixture
def acache():
    client = fakeredis.aioredis.FakeRedis()
    return AsyncCache(client, f"test-{uuid.uuid4().hex[:8]}", Stats())


async def test_gate_decision_is_cached_and_identity_scoped(acache):
    scorer = CountingScorer("adapter-A")
    gate = Gate(None, use_llm=False, scorer=scorer, cache=acache)
    d1, d2 = await gate.decide("how do I upload?"), await gate.decide("How do I  upload?")
    assert not d1.cached and d2.cached and scorer.calls == 1 and d2.selected == d1.selected == ["sdk"] and d2.method == "finetuned"
    other = Gate(None, use_llm=False, scorer=CountingScorer("adapter-B"), cache=acache)  # a retrained adapter must not see A's entries
    assert not (await other.decide("how do I upload?")).cached
    assert await other.purge_stale_cache() == 1  # A's entry is reclaimed once B is the live identity


async def test_gate_does_not_cache_fallback_decisions(acache):
    class Broken:
        def score(self, q): raise RuntimeError("cuda oom")
    llm = ScriptedLLM(say(json.dumps({"sdk": .1, "live": .9, "synthesis": 0})))
    gate = Gate(llm, scorer=Broken(), cache=acache)
    d = await gate.decide("what does it cost?")
    assert d.method == "llm" and d.warnings
    assert not await acache.client.keys(f"{acache.ns}:gate:*")  # the outage is not pinned into the cache
    assert not (await Gate(DownLLM(), use_llm=True, cache=acache).decide("x y z")).cached


async def test_gate_cache_stores_raw_scores_so_thresholds_apply_after_it(acache, monkeypatch):
    from adaptive_router.config import settings
    gate = Gate(None, use_llm=False, scorer=CountingScorer(), cache=acache)
    await gate.decide("q one")
    monkeypatch.setattr(settings, "gate_none_threshold", 0.95)  # now nothing clears the bar, with no invalidation needed
    d = await gate.decide("q one")
    assert d.cached and d.selected == []


async def test_gate_fails_open_when_redis_is_down():
    class Down:
        async def get(self, *a, **k): raise RedisConnectionError("down")
        set = scan_iter = delete = get
    scorer = CountingScorer()
    d = await Gate(None, use_llm=False, scorer=scorer, cache=AsyncCache(Down(), "x", Stats())).decide("hello there")
    assert d.method == "finetuned" and scorer.calls == 1


# ---- tracing -----------------------------------------------------------------------------------------------------------
@pytest.fixture
def traced(tmp_path):
    r = make_retriever(tmp_path, None)
    gate_llm = ScriptedLLM(say(json.dumps({"sdk": .5, "live": .5, "synthesis": .9})))
    orch = Orchestrator(Gate(gate_llm), {"sdk": SDKExpert(DownLLM(), r, use_llm=False), "live": LiveDocsExpert(DownLLM(), FakeLearn(), use_llm=False),
                                        "synthesis": SynthesisExpert(DownLLM(), use_llm=False)}, r, expert_timeout=5)
    yield orch
    r.close()


async def test_trace_records_activation_stage_latency_and_tokens(traced):
    resp = await traced.ask("compare upload_blob with the docs", "u")
    t = build_trace(resp, "compare upload_blob with the docs")
    assert t["gate"]["executed"] == ["sdk", "live", "synthesis"] and t["gate"]["method"] == "llm"
    assert set(t["stages_ms"]) >= {"gate", "experts", "synthesis", "judge", "total"} and t["stages_ms"]["total"] >= t["stages_ms"]["experts"]
    assert [e["expert"] for e in t["experts"]] == ["sdk", "live", "synthesis"] and t["citations"] > 0
    assert t["cost_usd"] == 0 and t["llm_calls"] == 1 and "query" not in t  # privacy: no raw query text by default
    assert len(t["query_sha"]) == 16


def test_trace_cost_uses_configured_prices(monkeypatch):
    from adaptive_router.agents.types import AskResponse, GateDecision, Usage
    from adaptive_router.config import settings
    monkeypatch.setattr(settings, "cost_per_1k_prompt_tokens", 2.0)
    monkeypatch.setattr(settings, "cost_per_1k_completion_tokens", 10.0)
    gate = GateDecision(scores={}, selected=[], executed=[], method="llm", usage=Usage(llm_calls=1, prompt_tokens=1000, completion_tokens=500))
    t = build_trace(AskResponse(request_id="r", query="q", gate=gate, experts=[], answer="a", confidence=1, citations=[]))
    assert t["cost_usd"] == pytest.approx(2.0 + 5.0)


async def test_trace_store_buffer_summary_and_file(traced, tmp_path):
    store = TraceStore(capacity=3, path=str(tmp_path / "t" / "traces.jsonl"))
    ids = []
    for q in ("compare a with the docs", "compare b with the docs", "compare c with the docs", "compare d with the docs"):
        ids.append(store.record(await traced.ask(q, "u"))["request_id"])
    assert [t["request_id"] for t in store.recent()] == ids[:0:-1]  # ring buffer keeps the newest 3, newest first
    assert store.get(ids[0]) is None and store.get(ids[3])["request_id"] == ids[3]
    s = store.summary()
    assert s["requests"] == 3 and s["expert_activations"]["synthesis"] == 3 and s["latency_ms"]["total"]["p95"] >= s["latency_ms"]["total"]["p50"]
    assert len((tmp_path / "t" / "traces.jsonl").read_text().splitlines()) == 4  # the file keeps everything


# ---- HTTP endpoints ----------------------------------------------------------------------------------------------------
def test_ask_is_traced_and_metrics_and_invalidation_are_guarded(monkeypatch):
    async def offline(self, *a, **k):
        raise LLMUnavailable("offline")
    from adaptive_router.config import settings
    from adaptive_router.learn import Learn
    from adaptive_router.main import orchestrator
    fake = FakeLearn()
    monkeypatch.setattr(OllamaLLM, "chat", offline)
    monkeypatch.setattr(orchestrator.gate, "scorer", None)
    monkeypatch.setattr(Learn, "search", lambda self, q, s, u: fake.search(q, s, u))
    monkeypatch.setattr(Learn, "fetch", lambda self, url: fake.fetch(url))
    with TestClient(app) as client:
        body = client.post("/v1/ask", json={"query": "Take a read-only point-in-time copy of a blob", "user_id": "u"}).json()
        trace = client.get(f"/v1/traces/{body['request_id']}").json()
        assert trace["gate"]["method"] == "heuristic" and trace["stages_ms"]["total"] > 0 and "query" not in trace
        assert client.get("/v1/traces/does-not-exist").status_code == 404
        assert client.get("/v1/traces?limit=1").json()[0]["request_id"] == body["request_id"]
        m = client.get("/v1/metrics").json()
        assert m["traces"]["requests"] >= 1 and m["gate"] == "llm" and m["retrieval_index"]  # the configured gate; the trace shows this request fell back
        # invalidation endpoint: closed by default, closed with a wrong token, open with the right one
        assert client.post("/v1/cache/invalidate", json={"scope": "all"}).status_code == 403
        monkeypatch.setattr(settings, "admin_token", "s3cret")
        assert client.post("/v1/cache/invalidate", json={"scope": "all"}, headers={"x-admin-token": "nope"}).status_code == 403
        removed = client.post("/v1/cache/invalidate", json={"scope": "all"}, headers={"x-admin-token": "s3cret"}).json()["removed"]
        assert set(removed) == {"retrieval", "gate", "answer", "learn"} and all(isinstance(n, int) for n in removed.values())
        assert client.get("/v1/metrics").json()["l1_entries"]["retrieval"] == 0  # the in-process tier was emptied too
        assert client.post("/v1/cache/invalidate", json={"scope": "bogus"}, headers={"x-admin-token": "s3cret"}).status_code == 422


def test_query_hash_is_normalised():
    assert query_hash("Upload  a BLOB ") == query_hash("upload a blob") != query_hash("upload a block")


# ---- regression gate ---------------------------------------------------------------------------------------------------
def _gate_module():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("check_regression", Path(__file__).parent.parent / "evaluation" / "check_regression.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _results():
    from pathlib import Path
    return json.loads((Path(__file__).parent.parent / "evaluation" / "results.json").read_text())


def test_regression_gate_passes_on_the_committed_baseline_and_fails_on_any_drop():
    from pathlib import Path
    cr, results = _gate_module(), _results()
    baseline = json.loads((Path(__file__).parent.parent / "evaluation" / "baseline.json").read_text())
    assert cr.compare(results, baseline, strict=True)[1] is False
    for path in (["retrieval", "frozen_12", "hybrid_rerank", "mrr_at_10"], ["summary", "routing_correct"], ["expert_selection", "heuristic", "frozen_28", "exact"]):
        broken = json.loads(json.dumps(results))
        node = broken
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] -= 0.05 if path[-1] != "routing_correct" else 1
        rows, failed = cr.compare(broken, baseline)
        assert failed and [r["status"] for r in rows].count("REGRESSION") == 1, path


def test_regression_gate_does_not_count_unmeasured_or_stale_metrics_as_passes():
    from pathlib import Path
    cr, results = _gate_module(), _results()
    baseline = json.loads((Path(__file__).parent.parent / "evaluation" / "baseline.json").read_text())
    stale = json.loads(json.dumps(results))
    stale["expert_selection"]["llm_carried_over"] = True
    rows, failed = cr.compare(stale, baseline)
    assert not failed and any(r["status"].startswith("SKIPPED") for r in rows)  # reported, not silently ok
    assert cr.compare(stale, baseline, strict=True)[1] is True
    missing = json.loads(json.dumps(results))
    del missing["retrieval"]["frozen_12"]["dense"]
    assert cr.compare(missing, baseline, strict=True)[1] is True


def test_a_failing_trace_recorder_cannot_turn_an_answer_into_an_error(monkeypatch):
    from adaptive_router import main
    from adaptive_router.agents.types import AskResponse, GateDecision

    async def fake_ask(query, user_id, providers=None, compare=None):
        return AskResponse(request_id="r", query=query, gate=GateDecision(scores={}, selected=[], executed=[], method="heuristic"),
                           experts=[], answer="ok", confidence=1, citations=[])
    monkeypatch.setattr(main.orchestrator, "ask", fake_ask)
    monkeypatch.setattr(main.traces, "record", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    with TestClient(app) as client:
        r = client.post("/v1/ask", json={"query": "anything at all", "user_id": "u"})
        assert r.status_code == 200 and r.json()["answer"] == "ok"
