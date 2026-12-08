import json
from pathlib import Path

import pytest

from adaptive_router.agents.gating import EXAMPLES, Gate, HeuristicGate, executed_for, select_experts
from adaptive_router.agents.llm import DownLLM
from helpers import ScriptedLLM, say


@pytest.mark.parametrize("scores,expected", [
    ({"sdk": .9, "live": .1, "synthesis": 0}, ["sdk"]),                    # top-1
    ({"sdk": .1, "live": .9, "synthesis": 0}, ["live"]),
    ({"sdk": .8, "live": .8, "synthesis": .1}, ["sdk", "live"]),           # top-2: runner-up clears the threshold
    ({"sdk": .8, "live": .4, "synthesis": .1}, ["sdk"]),                   # runner-up below threshold stays off
    ({"sdk": .5, "live": .5, "synthesis": .9}, ["synthesis"]),             # synthesis only as the top expert, and alone
    ({"sdk": .9, "live": .1, "synthesis": .85}, ["sdk"]),                  # a strong synthesis score that is not top-1 is ignored
    ({"sdk": .1, "live": .1, "synthesis": 0}, []),                         # nothing clears the none-threshold
])
def test_sparse_selection(scores, expected):
    assert select_experts(scores) == expected
    assert len(select_experts(scores)) <= 2


def test_synthesis_pulls_in_its_inputs():
    assert executed_for(["synthesis"]) == ["sdk", "live", "synthesis"]
    assert executed_for(["sdk"]) == ["sdk"] and executed_for([]) == []


def test_heuristic_gate_routes_known_shapes():
    gate = Gate(None, use_llm=False)
    import asyncio
    pick = lambda q: asyncio.run(gate.decide(q)).selected
    assert pick("Download a blob into a stream") == ["sdk"]
    assert pick("What is the latest Azure storage pricing?") == ["live"]
    assert pick("Compare my installed identity client with the latest guidance") == ["synthesis"]
    assert pick("Find the Python upload method and its current service limits") == ["sdk", "live"]
    assert pick("Thanks!") == []


async def test_llm_gate_parses_scores_and_uses_schema():
    llm = ScriptedLLM(say(json.dumps({"sdk": 0.1, "live": 0.95, "synthesis": 0.0})))
    decision = await Gate(llm).decide("what does it cost?")
    assert decision.method == "llm" and decision.selected == ["live"] and decision.usage.llm_calls == 1
    assert llm.requests[0]["schema"]["required"] == ["sdk", "live", "synthesis"]


@pytest.mark.parametrize("llm", [DownLLM(), ScriptedLLM(say("not json")), ScriptedLLM(say('{"sdk": 1}'))])
async def test_gate_falls_back_to_heuristic_when_llm_fails(llm):
    decision = await Gate(llm).decide("Download a blob into a stream")
    assert decision.method == "heuristic" and decision.selected == ["sdk"] and decision.warnings


def test_gate_scores_are_clamped():
    import asyncio
    llm = ScriptedLLM(say(json.dumps({"sdk": 7, "live": -3, "synthesis": 0.2})))
    assert asyncio.run(Gate(llm).decide("x y")).scores == {"sdk": 1.0, "live": 0.0, "synthesis": 0.2}


def test_few_shot_examples_do_not_leak_evaluation_queries():
    cases = json.loads((Path(__file__).parents[1] / "evaluation" / "routing_cases.json").read_text())
    seen = {c["query"].lower() for c in cases}
    assert not [q for q, _ in EXAMPLES if q.lower() in seen]


def test_routing_set_is_well_formed():
    cases = json.loads((Path(__file__).parents[1] / "evaluation" / "routing_cases.json").read_text())
    gold = {"sdk": ["sdk"], "live": ["live"], "both": ["sdk", "live"], "synthesis": ["synthesis"], "none": []}
    assert all(c["experts"] == gold[c["label"]] for c in cases)
    assert {c["split"] for c in cases} == {"frozen", "train", "val", "test"}
    assert len({c["query"].lower() for c in cases}) == len(cases)
    frozen = [c for c in cases if c["split"] == "frozen"]
    original = json.loads((Path(__file__).parents[1] / "evaluation" / "cases.json").read_text())
    assert [c["query"] for c in frozen] == [q for _, q, *_ in original]  # the developer-authored set stays intact and ordered
    assert HeuristicGate  # imported for the baseline comparison in evaluation/expert_eval.py


# ---- fine-tuned gate plumbing ------------------------------------------------------------------------------------------
class FakeScorer:
    def __init__(self, scores=None, fail=False):
        self.scores, self.fail = scores, fail

    def score(self, query):
        if self.fail:
            raise RuntimeError("CUDA out of memory")
        return self.scores


async def test_finetuned_scorer_is_preferred_and_skips_the_llm():
    llm = ScriptedLLM(say("{}"))
    d = await Gate(llm, scorer=FakeScorer({"sdk": .1, "live": .9, "synthesis": .0})).decide("what does it cost?")
    assert d.method == "finetuned" and d.selected == ["live"] and llm.requests == []


async def test_gate_falls_through_finetuned_then_llm_then_heuristic():
    llm = ScriptedLLM(say(json.dumps({"sdk": 0.1, "live": 0.95, "synthesis": 0.0})))
    d = await Gate(llm, scorer=FakeScorer(fail=True)).decide("what does it cost?")
    assert d.method == "llm" and d.selected == ["live"] and any("fine-tuned gate unavailable" in w for w in d.warnings)
    d = await Gate(DownLLM(), scorer=FakeScorer(fail=True)).decide("Download a blob into a stream")
    assert d.method == "heuristic" and d.selected == ["sdk"] and len(d.warnings) == 2


def test_gate_backend_selection(monkeypatch, tmp_path):
    from adaptive_router.config import settings
    monkeypatch.setattr(settings, "gate_adapter_path", str(tmp_path / "missing"))
    assert Gate.from_settings(DownLLM(), "auto").scorer is None  # no adapter on disk: quietly use the prompted gate
    h = Gate.from_settings(DownLLM(), "heuristic")
    assert h.scorer is None and not h.use_llm
    (tmp_path / "present").mkdir()
    (tmp_path / "present" / "gate_config.json").write_text("{}")
    monkeypatch.setattr(settings, "gate_adapter_path", str(tmp_path / "present"))
    assert Gate.from_settings(DownLLM(), "auto").scorer is not None and Gate.from_settings(DownLLM(), "llm").scorer is None


@pytest.mark.skipif(not (Path(__file__).parents[1] / "models" / "gate-lora" / "gate_config.json").exists(),
                    reason="fine-tuned gate not trained here (python training/train_gate.py grid && final)")
def test_real_finetuned_gate_routes_the_basic_shapes():
    from adaptive_router.agents.finetuned_gate import FineTunedScorer
    scorer = FineTunedScorer(Path(__file__).parents[1] / "models" / "gate-lora")
    pick = lambda q: select_experts(scorer.score(q))
    assert pick("thanks, that helps") == []
    assert pick("Which class lists the blobs in a container?") == ["sdk"]
    assert pick("What are the current storage account limits?") == ["live"]
    assert pick("Compare the installed BlobClient.upload_blob with the current documentation") == ["synthesis"]
    assert all(0 <= p <= 1 for p in scorer.score("anything").values())
