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


# ---- NLP layer integration and the "never a 500" guarantee ------------------------------------------------------------------
FAILING_QUERY = "I want to learn about Azure AI, which document should I refer first?"


class Spy(Expert):
    """Records the NLP focus it sees from inside the orchestrator's graph and asyncio tasks."""
    name = "live"
    seen = []

    async def run(self, query, upstream=None):
        from adaptive_router.nlp import current_focus
        Spy.seen.append(current_focus())
        return ExpertOutput(expert="live", status="ok", answer="Start with the Azure AI overview [1].", confidence=0.9,
                            citations=[__import__("adaptive_router.agents.types", fromlist=["Citation"]).Citation(
                                id=1, title="Azure AI overview", url="https://learn.microsoft.com/azure/ai/overview", source="microsoft-learn", expert="live")])


async def test_the_nlp_focus_reaches_the_experts_and_is_returned_in_the_response(retriever):
    Spy.seen.clear()
    r = await make(retriever, ScriptedLLM(gate_json(.1, .9, 0)), experts={"live": Spy(DownLLM())}).ask(FAILING_QUERY, "u")
    assert Spy.seen and Spy.seen[0].intent == "learn" and Spy.seen[0].search_query == "Azure AI documentation overview get started"
    assert r.understanding["intent"] == "learn" and r.understanding["topics"] == ["Azure AI"] and r.degraded is False


async def test_focus_does_not_leak_between_requests(retriever):
    from adaptive_router.nlp import current_focus
    await make(retriever, ScriptedLLM(gate_json(.1, .9, 0)), experts={"live": Spy(DownLLM())}).ask(FAILING_QUERY, "u")
    assert current_focus() is None


async def test_a_real_question_the_gate_calls_small_talk_is_routed_to_live_and_says_so(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(0, 0, 0)), experts={"live": Spy(DownLLM())}).ask(FAILING_QUERY, "u")
    assert r.gate.selected == ["live"] and r.gate.executed == ["live"] and r.answer != GREETING
    assert "routed to live" in r.gate.adjusted


async def test_a_learning_question_gets_the_live_expert_even_if_the_gate_only_chose_sdk(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(.9, .1, 0)), experts={"live": Spy(DownLLM())}).ask(FAILING_QUERY, "u")
    assert sorted(r.gate.executed) == ["live", "sdk"] and r.gate.adjusted


async def test_real_small_talk_is_still_small_talk(retriever):
    r = await make(retriever, ScriptedLLM(gate_json(0, 0, 0))).ask("hey, how is it going?", "u")
    assert r.experts == [] and r.answer == GREETING and not r.gate.adjusted and r.understanding["intent"] == "chitchat"


async def test_the_live_expert_prefers_official_docs_over_forum_threads_for_learning_questions(retriever):
    from adaptive_router.models import SearchResult

    class Mixed(FakeLearn):
        async def search(self, query, sources, user_id):
            self.queries = getattr(self, "queries", []) + [query]
            mk = lambda t, u: SearchResult(document_id=u, url=u, title=t, snippet=t, source="microsoft-learn", score=.5, retrieval_method="mcp")
            return [mk("what are the top applications from Azure AI Services?", "https://learn.microsoft.com/en-us/answers/questions/1/x"),
                    mk("Introduction to Azure AI services", "https://learn.microsoft.com/en-us/training/modules/intro/")]

    learn = Mixed()
    r = await make(retriever, ScriptedLLM(gate_json(.1, .9, 0)), learn=learn).ask(FAILING_QUERY, "u")
    live = next(e for e in r.experts if e.expert == "live")
    assert live.citations[0].url.endswith("/training/modules/intro/")  # [1] is the training module, not the Q&A thread
    assert learn.queries[0] == "Azure AI documentation overview get started"  # searched the rewritten query, not the chatter


async def test_ask_returns_a_degraded_answer_instead_of_raising_when_the_graph_crashes(retriever, monkeypatch):
    orch = make(retriever, ScriptedLLM(gate_json(.9, .1, 0)))

    async def boom(*a, **k):
        raise RuntimeError("graph exploded")
    monkeypatch.setattr(orch.graph, "ainvoke", boom)
    r = await orch.ask("Download a blob to a stream", "u")
    assert r.degraded and r.answer and r.confidence == 0.0 and any("internal error" in w for w in r.warnings)
    assert "graph exploded" not in json.dumps(r.model_dump())  # the exception text is not leaked to the client


async def test_ask_returns_a_degraded_answer_when_the_deadline_passes(retriever, monkeypatch):
    from adaptive_router.config import settings
    monkeypatch.setattr(settings, "ask_timeout_s", 0.3)
    orch = make(retriever, ScriptedLLM(gate_json(.8, .8, .1)), timeout=30, experts={"live": Slow(DownLLM())})
    r = await orch.ask("blob upload and its documented limits", "u")
    assert r.degraded and r.latency_ms < 5000 and any("exceeded" in w for w in r.warnings) and r.answer


async def test_ask_survives_even_when_the_fallback_retrieval_also_fails(retriever, monkeypatch):
    orch = make(retriever, ScriptedLLM(gate_json(.9, .1, 0)))
    monkeypatch.setattr(orch.graph, "ainvoke", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(orch.retriever, "retrieve", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("index gone")))
    r = await orch.ask("Download a blob to a stream", "u")
    assert r.degraded and "try again" in r.answer.lower()


@pytest.mark.parametrize("junk", ["  ", "x?", "日本語", "💥" * 40, "a" * 1999])
async def test_ask_handles_odd_input_without_raising(retriever, junk):
    r = await make(retriever, ScriptedLLM(gate_json(.9, .1, 0))).ask(junk, "u")
    assert r.answer
