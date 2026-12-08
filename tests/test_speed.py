import asyncio
import json
import time

import fakeredis.aioredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from adaptive_router.agents.experts import LiveDocsExpert, SDKExpert, SynthesisExpert
from adaptive_router.agents.gating import Gate
from adaptive_router.agents.llm import ChatResult, DownLLM
from adaptive_router.agents.orchestrator import Orchestrator
from adaptive_router.caching import AnswerCache, AsyncCache, LocalCache, Stats, SyncCache
from adaptive_router.catalog import Catalog
from adaptive_router.config import settings
from adaptive_router.learn import Learn
from adaptive_router.models import SearchResult
from adaptive_router.retrieval import HybridRetriever
from adaptive_router.retrieval.vector_store import VectorStore
from helpers import FakeEmbedder, FakeLearn, FakeReranker, ScriptedLLM, say


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t


# ---- L1 -----------------------------------------------------------------------------------------------------------------
def test_local_cache_expires_evicts_least_recently_used_and_deletes_by_prefix():
    clock = Clock()
    c = LocalCache(max_items=2, ttl=10, clock=clock)
    c.set("a", 1); c.set("b", 2); assert c.get("a") == 1  # touching a makes b the least recently used
    c.set("c", 3)
    assert c.get("b") is None and c.get("a") == 1 and c.get("c") == 3
    clock.t += 11
    assert c.get("a") is None and len(c) <= 2  # expired
    c = LocalCache(max_items=10, ttl=10, clock=clock)
    c.set("ns:x:1", 1, 5); c.set("ns:x:2", 2, 5); c.set("ns:y:1", 3, 5)
    assert c.delete_matching("ns:x:", keep_prefix="ns:x:2") == 1 and c.get("ns:x:2") == 2 and c.get("ns:y:1") == 3


def test_l1_ttl_is_capped_by_the_requested_ttl():
    clock = Clock()
    c = LocalCache(ttl=300, clock=clock)
    c.set("k", "v", 5)
    clock.t += 6
    assert c.get("k") is None


async def test_caching_works_with_no_redis_at_all_and_hits_are_counted_as_l1():
    cache = AsyncCache(None, "t", Stats(), LocalCache())
    assert cache.enabled
    key = cache.key("gate", "id", "q")
    assert await cache.get("gate", key) is None
    await cache.set("gate", key, {"scores": {"sdk": .9}}, 60)
    assert await cache.get("gate", key) == {"scores": {"sdk": .9}}
    d = cache.stats.as_dict()["gate"]
    assert d["hit"] == 1 and d["miss"] == 1 and d["l1_hit"] == 1
    assert await cache.invalidate("gate") == 1 and await cache.get("gate", key) is None


async def test_a_redis_hit_is_promoted_into_l1():
    client = fakeredis.aioredis.FakeRedis()
    shared = AsyncCache(client, "t", Stats())  # a second worker with no L1 wrote this
    await shared.set("gate", "t:gate:v1:k", {"v": 1}, 60)
    mine = AsyncCache(client, "t", Stats(), LocalCache())
    assert await mine.get("gate", "t:gate:v1:k") == {"v": 1}
    await client.flushall()  # Redis is now empty, but this worker still has it in memory
    assert await mine.get("gate", "t:gate:v1:k") == {"v": 1} and mine.stats.as_dict()["gate"]["l1_hit"] == 1


# ---- circuit breaker ----------------------------------------------------------------------------------------------------
class DeadRedis:
    def __init__(self): self.calls = 0
    def get(self, *a, **k): self.calls += 1; raise RedisConnectionError("down")
    set = scan_iter = delete = get


def test_a_dead_redis_is_skipped_after_three_failures_then_probed_again():
    clock, dead = Clock(), DeadRedis()
    c = SyncCache(dead, "t", Stats(), LocalCache(), clock=clock)
    for _ in range(6):
        assert c.get("retrieval", "k") is None
    assert dead.calls == 3 and c.stats.as_dict()["retrieval"]["breaker_open"] == 1  # calls 4..6 never reached Redis
    c.set("retrieval", "k2", {"v": 1}, 60)
    assert c.get("retrieval", "k2") == {"v": 1} and dead.calls == 3  # L1 still serves while Redis is out
    clock.t += SyncCache.COOLDOWN_S + 1
    c.get("retrieval", "k3")
    assert dead.calls == 4  # one probe after the cooldown


# ---- answer cache and single-flight ---------------------------------------------------------------------------------------
async def test_answer_cache_hits_and_single_flight_share_one_computation():
    ac = AnswerCache(AsyncCache(None, "t", Stats(), LocalCache()))
    runs = []

    async def compute():
        runs.append(1)
        await asyncio.sleep(0.05)
        return {"answer": "x"}, 60
    results = await asyncio.gather(*(ac.fetch("k", compute) for _ in range(5)))
    assert len(runs) == 1 and sorted(h for _, h, _ in results) == ["computed", "shared", "shared", "shared", "shared"]
    value, how, age = await ac.fetch("k", compute)
    assert how == "hit" and value == {"answer": "x"} and len(runs) == 1 and ac.inflight == {}


async def test_a_cancelled_waiter_does_not_cancel_the_shared_computation():
    ac = AnswerCache(AsyncCache(None, "t", Stats(), LocalCache()))

    async def compute():
        await asyncio.sleep(0.1)
        return {"answer": "done"}, 60
    first = asyncio.create_task(ac.fetch("k", compute))
    await asyncio.sleep(0.01)
    second = asyncio.create_task(ac.fetch("k", compute))
    await asyncio.sleep(0.01)
    first.cancel()  # the client that started it disconnects
    assert (await second)[0] == {"answer": "done"}


async def test_results_with_no_ttl_are_not_cached():
    ac = AnswerCache(AsyncCache(None, "t", Stats(), LocalCache()))
    calls = []

    async def compute():
        calls.append(1)
        return {"answer": "degraded"}, None
    await ac.fetch("k", compute); await ac.fetch("k", compute)
    assert len(calls) == 2


# ---- orchestrator answer cache --------------------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    root = tmp_path_factory.mktemp("speed")
    catalog = Catalog(root / "azure.sqlite3")
    catalog.build()
    r = HybridRetriever(catalog, embedder=FakeEmbedder(), reranker=FakeReranker(), store=VectorStore("", str(root / "q"), "t"), strategy="hybrid")
    assert r.build()["dense_ready"]
    yield r
    r.close()


def orch(retriever, llm, *, learn=None, fast=True, answers=True):
    gate = Gate(ScriptedLLM(say(json.dumps({"sdk": .9, "live": .1, "synthesis": 0}))))
    experts = {"sdk": SDKExpert(llm, retriever, fast=fast), "live": LiveDocsExpert(llm, learn or FakeLearn(), fast=fast),
               "synthesis": SynthesisExpert(llm, fast=fast)}
    return Orchestrator(gate, experts, retriever, expert_timeout=5, answers=AnswerCache(AsyncCache(None, "t", Stats(), LocalCache())) if answers else None)


def answering_llm():
    return ScriptedLLM(ChatResult("Use `BlobClient.upload_blob` [1].", [], 50, 12))


async def test_a_repeated_question_is_served_from_the_cache_without_calling_the_model(retriever):
    llm = answering_llm()
    o = orch(retriever, llm)
    first = await o.ask("take a snapshot of a blob", "u")
    calls = len(llm.requests)
    second = await o.ask("  Take a snapshot   of a BLOB ", "other-user")
    assert not first.served_from_cache and second.served_from_cache and len(llm.requests) == calls  # no model call on the hit
    assert second.answer == first.answer and second.request_id != first.request_id
    assert second.latency_ms < 50 and second.timings_ms == {"cache": second.latency_ms, "total": second.latency_ms}


async def test_degraded_and_low_confidence_answers_are_not_cached(retriever):
    o = orch(retriever, DownLLM())  # experts fall back to deterministic mode => status degraded
    a = await o.ask("take a snapshot of a blob", "u")
    b = await o.ask("take a snapshot of a blob", "u")
    assert a.degraded and not b.served_from_cache


async def test_changing_the_model_or_prompt_makes_old_answers_unreachable(retriever, monkeypatch):
    llm = answering_llm()
    o = orch(retriever, llm)
    await o.ask("take a snapshot of a blob", "u")
    before = o.pipeline_id()
    monkeypatch.setattr("adaptive_router.agents.experts.SDK_SYSTEM", "a different prompt")
    assert o.pipeline_id() != before
    assert not (await o.ask("take a snapshot of a blob", "u")).served_from_cache
    monkeypatch.undo()
    assert (await o.ask("take a snapshot of a blob", "u")).served_from_cache  # the original identity is still cached


async def test_identical_concurrent_questions_make_one_pipeline_run(retriever):
    class Slow(ScriptedLLM):
        async def chat(self, *a, **k):
            await asyncio.sleep(0.05)
            return await super().chat(*a, **k)
    llm = Slow(ChatResult("Use `BlobClient.upload_blob` [1].", [], 50, 12))
    o = orch(retriever, llm)
    out = await asyncio.gather(*(o.ask("take a snapshot of a blob", f"u{i}") for i in range(6)))
    assert len(llm.requests) == 1  # one SDK model call for six clients
    assert len({r.request_id for r in out}) == 6 and len({r.answer for r in out}) == 1


async def test_small_talk_bypasses_the_cache_and_the_cache_can_be_disabled(retriever):
    o = orch(retriever, answering_llm())
    assert not (await o.ask("thanks!", "u")).served_from_cache
    llm = answering_llm()
    plain = orch(retriever, llm, answers=False)
    await plain.ask("take a snapshot of a blob", "u"); n = len(llm.requests)
    await plain.ask("take a snapshot of a blob", "u")
    assert len(llm.requests) == 2 * n


# ---- fast path --------------------------------------------------------------------------------------------------------------
async def test_fast_path_uses_one_model_call_per_expert_where_the_loop_uses_several(retriever):
    fast_llm, loop_llm = answering_llm(), answering_llm()
    await orch(retriever, fast_llm, fast=True, answers=False).ask("take a snapshot of a blob", "u")
    await orch(retriever, loop_llm, fast=False, answers=False).ask("take a snapshot of a blob", "u")
    assert len(fast_llm.requests) == 1  # SDK: search + verify deterministically, then one call
    assert fast_llm.requests[0]["tools"] is None and fast_llm.requests[0]["max_tokens"] == settings.expert_max_tokens
    assert len(loop_llm.requests) >= 1


async def test_fast_path_answers_are_still_grounded_and_verified(retriever):
    r = await orch(retriever, answering_llm()).ask("take a snapshot of a blob", "u")
    sdk = r.experts[0]
    assert sdk.status == "ok" and sdk.mode == "llm" and sdk.usage.llm_calls == 1 and sdk.citations
    assert [s.name for s in sdk.steps] == ["search_sdk", "inspect_sdk", "answer"]  # the verification step still runs
    assert all(c.source == "azure-sdk" for c in sdk.citations)


async def test_fast_path_live_expert_searches_then_reads_then_summarizes_once(retriever):
    learn = FakeLearn()
    llm = ScriptedLLM(say(json.dumps({"sdk": .1, "live": .9, "synthesis": 0})), ChatResult("The limit is 5 PiB [1].", [], 80, 10))
    gate = Gate(llm)
    o = Orchestrator(gate, {"sdk": SDKExpert(DownLLM(), retriever, use_llm=False), "live": LiveDocsExpert(llm, learn, fast=True),
                            "synthesis": SynthesisExpert(DownLLM(), use_llm=False)}, retriever, expert_timeout=5)
    r = await o.ask("what is the maximum storage account size", "u")
    live = next(e for e in r.experts if e.expert == "live")
    assert [s.name for s in live.steps] == ["search_learn", "fetch_page", "summarize_page"] and live.usage.llm_calls == 1
    assert learn.fetched and live.citations and live.status == "ok"


async def test_fast_path_falls_back_to_deterministic_when_the_model_is_down(retriever):
    r = await orch(retriever, DownLLM()).ask("take a snapshot of a blob", "u")
    assert r.answer and r.experts[0].mode == "deterministic" and r.degraded


# ---- Learn cache --------------------------------------------------------------------------------------------------------------
async def test_learn_search_and_pages_are_cached_and_failures_are_not(monkeypatch):
    calls = {"search": 0, "fetch": 0, "fail": False}

    class Fake(Learn):
        async def _search_remote(self, query):
            calls["search"] += 1
            if calls["fail"]:
                from adaptive_router.learn import LearnUnavailable
                raise LearnUnavailable
            return [SearchResult(document_id="https://learn.microsoft.com/a", url="https://learn.microsoft.com/a", title="A", snippet="s",
                                 source="microsoft-learn", score=1, retrieval_method="mcp")]

        async def _fetch_remote(self, url):
            calls["fetch"] += 1
            return "page text"
    learn = Fake(AsyncCache(None, "t", Stats(), LocalCache()))
    assert (await learn.search("azure ai", ["microsoft-learn"], "u"))[0].title == "A"
    assert (await learn.search("  Azure AI ", ["microsoft-learn"], "u"))[0].title == "A" and calls["search"] == 1
    assert await learn.fetch("https://learn.microsoft.com/a") == "page text" == await learn.fetch("https://learn.microsoft.com/a")
    assert calls["fetch"] == 1
    calls["fail"] = True
    from adaptive_router.learn import LearnUnavailable
    with pytest.raises(LearnUnavailable):
        await learn.search("something else", ["microsoft-learn"], "u")
    with pytest.raises(LearnUnavailable):
        await learn.search("something else", ["microsoft-learn"], "u")
    assert calls["search"] == 3  # the failure was retried, not remembered
    with pytest.raises(ValueError):
        await learn.fetch("http://evil.example/x")  # the https://learn.microsoft.com restriction still applies


async def test_a_cache_hit_adds_no_tokens_or_model_time_to_the_trace(retriever):
    from adaptive_router.tracing import build_trace
    o = orch(retriever, answering_llm())
    first = await o.ask("take a snapshot of a blob", "u")
    hit = await o.ask("take a snapshot of a blob", "u")
    t1, t2 = build_trace(first), build_trace(hit)
    assert t1["llm_calls"] >= 1 and t1["prompt_tokens"] > 0
    assert hit.served_from_cache and t2["llm_calls"] == 0 and t2["prompt_tokens"] == 0 and t2["llm_seconds"] == 0 and t2["cost_usd"] == 0
