import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from adaptive_router.agents.experts import Expert, LiveDocsExpert, SDKExpert, SynthesisExpert
from adaptive_router.agents.gating import Gate
from adaptive_router.agents.llm import DownLLM, LLMUnavailable, OllamaLLM
from adaptive_router.agents.orchestrator import GREETING, Orchestrator
from adaptive_router.agents.types import ExpertOutput
from adaptive_router.catalog import Catalog
from adaptive_router.main import app
from adaptive_router.retrieval import HybridRetriever
from adaptive_router.retrieval.vector_store import VectorStore
from helpers import FakeEmbedder, FakeLearn, FakeReranker, ScriptedLLM, say


def gate_json(sdk, live, synthesis):
    return say(json.dumps({"sdk": sdk, "live": live, "synthesis": synthesis}))


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    root = tmp_path_factory.mktemp("orch")
    catalog = Catalog(root / "azure.sqlite3")
    catalog.build()
    r = HybridRetriever(catalog, embedder=FakeEmbedder(), reranker=FakeReranker(), store=VectorStore("", str(root / "q"), "t"),
                        strategy="hybrid")
    assert r.build()["dense_ready"]
    yield r
    r.close()


def make(retriever, gate_llm, *, expert_llm=None, learn=None, timeout=5.0, experts=None):
    expert_llm = expert_llm or DownLLM()
    learn = learn or FakeLearn()
    built = {"sdk": SDKExpert(expert_llm, retriever, use_llm=False), "live": LiveDocsExpert(expert_llm, learn, use_llm=False),
             "synthesis": SynthesisExpert(expert_llm, use_llm=False)}
    built.update(experts or {})
    return Orchestrator(Gate(gate_llm), built, retriever, expert_timeout=timeout)


async def test_single_expert_is_activated_and_others_stay_idle(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(.9, .1, 0))).ask("take a snapshot of a blob", "u")
    assert r.gate.selected == ["sdk"] and [e.expert for e in r.experts] == ["sdk"]
    assert r.citations and r.answer and 0 < r.confidence <= 1


async def test_two_experts_run_in_parallel_and_citations_are_numbered_globally(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(.8, .8, .1))).ask("blob upload and its documented limits", "u")
    assert sorted(e.expert for e in r.experts) == ["live", "sdk"]
    assert [c.id for c in r.citations] == list(range(1, len(r.citations) + 1))
    assert {c.source for c in r.citations} == {"azure-sdk", "microsoft-learn"}


async def test_comparison_runs_both_sources_then_synthesis(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(.5, .5, .9))).ask("compare upload_blob with the docs", "u")
    assert r.gate.selected == ["synthesis"] and r.gate.executed == ["sdk", "live", "synthesis"]
    assert [e.expert for e in r.experts] == ["sdk", "live", "synthesis"]
    assert r.answer.startswith("Installed SDK:") or "Comparison" in r.answer or "Installed SDK" in r.answer


async def test_greeting_activates_no_expert(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(0, 0, 0))).ask("thanks!", "u")
    assert r.experts == [] and r.answer == GREETING and r.citations == []


async def test_gate_outage_falls_back_to_the_heuristic_gate(retriever):
    r = await make(retriever, DownLLM()).ask("Download a blob into a stream", "u")
    assert r.gate.method == "heuristic" and r.degraded and r.answer
    assert any("heuristic gate" in w for w in r.warnings)


class Slow(Expert):
    name = "live"

    async def run(self, query, upstream=None):
        await asyncio.sleep(5)


class Broken(Expert):
    name = "sdk"

    async def run(self, query, upstream=None):
        raise RuntimeError("kaboom with secret detail")


async def test_timed_out_expert_degrades_without_failing_the_request(retriever):
    orch = make(retriever, ScriptedLLM(gate_json(.8, .8, .1)), timeout=0.2, experts={"live": Slow(DownLLM())})
    r = await orch.ask("blob upload and its documented limits", "u")
    live = next(e for e in r.experts if e.expert == "live")
    assert live.status == "timeout" and r.degraded and r.answer and r.citations
    assert any("timed out" in w for w in r.warnings)
    assert r.confidence < next(e for e in r.experts if e.expert == "sdk").confidence  # discounted for the missing expert


async def test_crashing_expert_is_contained_and_its_message_is_not_leaked(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(.8, .8, .1)), experts={"sdk": Broken(DownLLM())}).ask("blob upload and docs", "u")
    assert next(e for e in r.experts if e.expert == "sdk").status == "error"
    assert r.answer and "secret detail" not in json.dumps(r.model_dump())


async def test_when_every_expert_fails_the_raw_retrieval_fallback_answers(retriever):
    orch = make(retriever, ScriptedLLM(gate_json(.9, .1, 0)), experts={"sdk": Broken(DownLLM())})
    r = await orch.ask("upload blob", "u")
    assert r.degraded and r.confidence == 0.0 and r.citations and "closest installed-SDK" in r.answer
    assert any("every expert failed" in w for w in r.warnings)


async def test_live_outage_keeps_the_sdk_half_of_a_comparison(retriever):
    orch = make(retriever, ScriptedLLM(gate_json(.5, .5, .9)), learn=FakeLearn(fail=True))
    r = await orch.ask("compare upload_blob with the docs", "u")
    assert next(e for e in r.experts if e.expert == "live").status == "error"
    assert r.answer and r.degraded and any("unavailable" in w.lower() for w in r.warnings)


# ---- over HTTP ---------------------------------------------------------------------------------------------------------
def test_ask_endpoint_end_to_end_with_the_llm_offline(monkeypatch):
    async def offline(self, *a, **k):
        raise LLMUnavailable("offline")
    monkeypatch.setattr(OllamaLLM, "chat", offline)
    from adaptive_router.main import orchestrator
    monkeypatch.setattr(orchestrator.gate, "scorer", None)  # pin the gate: do not depend on a locally trained adapter being present
    from adaptive_router.learn import Learn
    fake = FakeLearn()
    monkeypatch.setattr(Learn, "search", lambda self, q, s, u: fake.search(q, s, u))
    monkeypatch.setattr(Learn, "fetch", lambda self, url: fake.fetch(url))
    with TestClient(app) as client:
        body = client.post("/v1/ask", json={"query": "Take a read-only point-in-time copy of a blob", "user_id": "u"}).json()
        assert body["gate"]["method"] == "heuristic" and body["gate"]["selected"] == ["sdk"]
        assert body["answer"] and body["degraded"] and body["citations"][0]["url"].startswith("https://learn.microsoft.com/")
        assert body["experts"][0]["mode"] == "deterministic" and body["experts"][0]["latency_ms"] > 0
        assert client.post("/v1/ask", json={"query": "x", "user_id": "u"}).status_code == 422  # validation still applies
        assert client.get("/health").json()["agents"]["llm"]
