import pytest

from adaptive_router.agents import experts as experts_module
from adaptive_router.agents.experts import LiveDocsExpert, SDKExpert, SynthesisExpert
from adaptive_router.agents.judge import judge
from adaptive_router.agents.llm import DownLLM
from adaptive_router.agents.loop import Tool, run_loop
from adaptive_router.agents.sdk_tools import inspect_symbol
from adaptive_router.agents.types import Citation, ExpertOutput
from adaptive_router.catalog import Catalog
from adaptive_router.learn import Learn
from adaptive_router.retrieval import HybridRetriever
from adaptive_router.retrieval.vector_store import VectorStore
from helpers import FakeEmbedder, FakeLearn, FakeReranker, ScriptedLLM, call, say


@pytest.fixture(scope="module")
def retriever(tmp_path_factory):
    root = tmp_path_factory.mktemp("agents")
    catalog = Catalog(root / "azure.sqlite3")
    catalog.build()
    r = HybridRetriever(catalog, embedder=FakeEmbedder(), reranker=FakeReranker(), store=VectorStore("", str(root / "q"), "t"),
                        strategy="hybrid")
    assert r.build()["dense_ready"]
    yield r
    r.close()


# ---- the installed-SDK inspection tool ---------------------------------------------------------------------------------
def test_inspect_symbol_checks_the_installed_package():
    ok = inspect_symbol("BlobClient.upload_blob")
    assert ok["exists"] and "data" in ok["signature"] and ok["module"] == "azure.storage.blob"
    assert inspect_symbol("DefaultAzureCredential")["exists"]
    assert not inspect_symbol("BlobClient.upload_everything")["exists"]
    assert not inspect_symbol("TotallyMadeUp")["exists"]
    assert inspect_symbol("BlobClient.get_page_ranges")["deprecated"]


# ---- the tool loop -----------------------------------------------------------------------------------------------------
async def test_loop_runs_tools_then_returns_final_text():
    async def add(a: int, b: int) -> str:
        return str(a + b)
    llm = ScriptedLLM(call("add", a=2, b=3), say("the answer is 5"))
    res = await run_loop(llm, "sys", "q", [Tool("add", "adds", {"type": "object"}, add)])
    assert res.text == "the answer is 5" and [s.name for s in res.steps] == ["chat", "add", "chat"]
    assert llm.requests[1]["messages"][-1] == {"role": "tool", "tool_name": "add", "content": "5"}
    assert res.usage.llm_calls == 2


async def test_loop_survives_unknown_tools_bad_args_and_failing_tools():
    async def boom() -> str:
        raise RuntimeError("secret internals")
    llm = ScriptedLLM(call("nope"), call("boom"), call("boom", extra=1), say("done"))
    res = await run_loop(llm, "s", "q", [Tool("boom", "x", {"type": "object"}, boom)], max_steps=5)
    assert res.text == "done"
    tool_msgs = [m["content"] for m in llm.requests[-1]["messages"] if m["role"] == "tool"]
    assert "unknown tool" in tool_msgs[0] and "failed (RuntimeError)" in tool_msgs[1] and "bad arguments" in tool_msgs[2]
    assert "secret internals" not in " ".join(tool_msgs)  # exception text is not shown to the model


async def test_loop_is_bounded_and_withholds_tools_on_the_last_turn():
    async def noop() -> str:
        return "ok"
    llm = ScriptedLLM(call("noop"), call("noop"), say("forced answer"))
    res = await run_loop(llm, "s", "q", [Tool("noop", "x", {"type": "object"}, noop)], max_steps=3)
    assert res.text == "forced answer" and llm.requests[-1]["tools"] is None


# ---- SDK expert --------------------------------------------------------------------------------------------------------
async def test_sdk_expert_llm_loop_cites_only_real_evidence(retriever):
    llm = ScriptedLLM(call("search_sdk", query="upload blob"), call("inspect_sdk", symbol="BlobClient.upload_blob"),
                      say("Use BlobClient.upload_blob [1]. Also see a made-up thing [99]."))
    out = await SDKExpert(llm, retriever).run("upload a blob")
    assert out.status == "ok" and out.mode == "llm"
    assert [c.id for c in out.citations] == [1] and out.citations[0].url.startswith("https://learn.microsoft.com/")
    assert out.confidence > 0 and out.usage.llm_calls == 3
    assert {s.name for s in out.steps} >= {"search_sdk", "inspect_sdk"}


async def test_sdk_expert_deterministic_when_llm_is_down(retriever):
    out = await SDKExpert(DownLLM(), retriever).run("upload a blob")
    assert out.status == "degraded" and out.mode == "deterministic" and out.usable
    assert out.citations and any("LLM unavailable" in w for w in out.warnings)
    assert out.citations[0].title in out.answer


async def test_sdk_expert_drops_symbols_that_fail_verification(retriever, monkeypatch):
    monkeypatch.setattr(experts_module, "inspect_symbol",
                        lambda s: {"symbol": s, "exists": False, "reason": "gone"})
    out = await SDKExpert(DownLLM(), retriever).run("upload a blob")
    assert out.citations == [] and out.confidence == 0.0
    assert any("unverifiable" in w for w in out.warnings)


async def test_sdk_expert_runs_without_any_llm(retriever):
    out = await SDKExpert(DownLLM(), retriever, use_llm=False).run("upload a blob")
    assert out.mode == "deterministic" and out.usage.llm_calls == 0


# ---- Live docs expert --------------------------------------------------------------------------------------------------
async def test_live_expert_fetches_and_summarises_a_page():
    learn = FakeLearn()
    llm = ScriptedLLM(call("search_learn", query="limits"), call("fetch_page", id=2), say("The limit is 5 PiB [2]."))
    out = await LiveDocsExpert(llm, learn).run("what is the limit?")
    assert learn.fetched == ["https://learn.microsoft.com/azure/doc2"]
    assert out.status == "ok" and [c.id for c in out.citations] == [2] and out.confidence >= 0.8


async def test_live_citations_carry_their_search_position_and_no_invented_score():
    llm = ScriptedLLM(call("search_learn", query="limits"), call("fetch_page", id=2), say("The limit is 5 PiB [2]; see also [1]."))
    out = await LiveDocsExpert(llm, FakeLearn()).run("what is the limit?")
    assert {c.id: (c.rank, c.score) for c in out.citations} == {1: (1, None), 2: (2, None)}  # position in the cloud's results, never a made-up relevance


async def test_live_expert_reads_the_top_page_when_the_model_skips_fetching():
    learn = FakeLearn()
    llm = ScriptedLLM(call("search_learn", query="limits"), say("From a snippet [1]."), say("From the page: 5 PiB [1]."))
    out = await LiveDocsExpert(llm, learn).run("what is the limit?")
    assert learn.fetched == ["https://learn.microsoft.com/azure/doc1"] and "5 PiB" in out.answer
    assert "fetch_page" in [s.name for s in out.steps]


async def test_live_expert_cannot_be_steered_to_arbitrary_urls():
    learn = FakeLearn()
    llm = ScriptedLLM(call("search_learn", query="x"), call("fetch_page", id=99), say("nothing [1]"), say("page [1]"))
    await LiveDocsExpert(llm, learn).run("x")
    assert all(u.startswith("https://learn.microsoft.com/") for u in learn.fetched)
    with pytest.raises(ValueError):
        await Learn().fetch("https://evil.example/page")
    with pytest.raises(ValueError):
        await Learn().fetch("http://learn.microsoft.com/insecure")


async def test_live_expert_degrades_without_llm_and_errors_without_learn():
    out = await LiveDocsExpert(DownLLM(), FakeLearn()).run("limits")
    assert out.status == "degraded" and out.usable and out.confidence < 0.7
    gone = await LiveDocsExpert(ScriptedLLM(say("x")), FakeLearn(fail=True)).run("limits")
    assert gone.status == "error" and not gone.usable and "unavailable" in gone.warnings[0]


# ---- Synthesis expert --------------------------------------------------------------------------------------------------
def _out(expert, answer, conf, cites):
    return ExpertOutput(expert=expert, status="ok", answer=answer, confidence=conf, citations=[
        Citation(id=i, title=t, url=u, source="azure-sdk" if expert == "sdk" else "microsoft-learn", expert=expert, snippet=t)
        for i, (t, u) in enumerate(cites, 1)])


UP = {"sdk": _out("sdk", "SDK has upload_blob [1].", .9, [("BlobClient.upload_blob", "https://learn.microsoft.com/sdk1")]),
      "live": _out("live", "Docs limit is 5 PiB [1].", .7, [("Limits", "https://learn.microsoft.com/docs1")])}


async def test_synthesis_merges_both_sides_with_a_single_numbering():
    llm = ScriptedLLM(say("SDK uploads [1]; docs say 5 PiB [2]; they agree [1][2]."))
    out = await SynthesisExpert(llm).run("compare", UP)
    assert out.status == "ok" and [c.id for c in out.citations] == [1, 2]
    assert out.confidence == pytest.approx(0.7 * 0.9, abs=0.01)  # bounded by the weaker input


async def test_synthesis_degrades_to_side_by_side_with_remapped_refs():
    out = await SynthesisExpert(DownLLM()).run("compare", UP)
    assert out.status == "degraded" and "Installed SDK:" in out.answer and "Current docs:" in out.answer
    assert "[1]" in out.answer and "[2]" in out.answer  # the docs side's local [1] became global [2]
    assert [c.url for c in out.citations] == ["https://learn.microsoft.com/sdk1", "https://learn.microsoft.com/docs1"]


async def test_synthesis_is_one_sided_when_an_input_failed():
    failed = ExpertOutput(expert="live", status="timeout")
    out = await SynthesisExpert(DownLLM()).run("compare", {"sdk": UP["sdk"], "live": failed})
    assert out.usable and any("one-sided" in w for w in out.warnings) and out.confidence < 0.9 * 0.7
    nothing = await SynthesisExpert(DownLLM()).run("compare", {"sdk": failed, "live": failed})
    assert nothing.status == "error"


# ---- Judge -------------------------------------------------------------------------------------------------------------
def test_judge_renumbers_citations_globally_and_labels_sources():
    j = judge([UP["sdk"], UP["live"]], ["sdk", "live"])
    assert "[1]" in j.answer and "[2]" in j.answer  # both experts wrote [1]; the second was rewritten
    assert [(c.id, c.expert) for c in j.citations] == [(1, "sdk"), (2, "live")]
    assert j.confidence == pytest.approx((0.9 + 0.7) / 2, abs=0.001)
    assert j.answer.startswith("Installed SDK: ")


def test_judge_discounts_confidence_when_an_activated_expert_failed():
    j = judge([UP["sdk"], ExpertOutput(expert="live", status="timeout", warnings=["live expert timed out after 1s"])], ["sdk", "live"])
    assert j.confidence == pytest.approx(0.9 * 0.5) and any("timed out" in w for w in j.warnings)


def test_judge_prefers_synthesis_unless_it_is_low_confidence():
    good = _out("synthesis", "Comparison [1].", .8, [("X", "https://learn.microsoft.com/x")])
    assert judge([UP["sdk"], UP["live"], good], ["synthesis"]).answer.startswith("Comparison [1].")
    weak = good.model_copy(update={"confidence": 0.2})
    j = judge([UP["sdk"], UP["live"], weak], ["synthesis"])
    assert "Installed SDK:" in j.answer and any("low confidence" in w.lower() for w in j.warnings)


def test_judge_flags_low_confidence_answers_instead_of_asserting_them():
    j = judge([_out("sdk", "Maybe [1].", .2, [("A", "https://learn.microsoft.com/a")])], ["sdk"])
    assert j.answer.startswith("(low confidence)") and any("low confidence" in w for w in j.warnings)


def test_judge_with_nothing_usable_returns_empty():
    j = judge([ExpertOutput(expert="sdk", status="error")], ["sdk"])
    assert j.answer == "" and j.confidence == 0 and j.warnings


async def test_sdk_expert_warns_and_discounts_when_it_cites_a_deprecated_symbol(retriever, monkeypatch):
    real = experts_module.inspect_symbol

    def deprecated(symbol):
        return {**real(symbol), "deprecated": True}
    llm = ScriptedLLM(call("search_sdk", query="upload blob"), say("Use the first hit [1]."))
    plain = await SDKExpert(llm, retriever).run("upload a blob")
    monkeypatch.setattr(experts_module, "inspect_symbol", deprecated)
    llm = ScriptedLLM(call("search_sdk", query="upload blob"), say("Use the first hit [1]."))
    out = await SDKExpert(llm, retriever).run("upload a blob")
    assert any("deprecated in the installed SDK" in w for w in out.warnings)
    assert out.confidence == pytest.approx(plain.confidence * 0.7, abs=0.002)
