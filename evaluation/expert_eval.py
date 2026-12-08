"""Expert-selection accuracy for the gating step (Phase 2).

A case is correct when the set of experts the gate *selects* equals the gold set (see routing_cases.json):
  sdk -> {sdk}   live -> {live}   both -> {sdk, live}   synthesis -> {synthesis}   none -> {}
`route_equiv` maps a selection back onto the original four routes so it can be compared with the old 24/28 routing number.
"""
import asyncio
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from adaptive_router.agents.gating import GATE_SYSTEM, Gate, executed_for, select_experts
from adaptive_router.agents.llm import LLMUnavailable, OllamaLLM

CASES = Path(__file__).parent / "routing_cases.json"
CACHE = Path(".arr/gate-cache.json")
LABELS = ("sdk", "live", "both", "synthesis", "none")


def route_equiv(selected: list[str]) -> str:
    s = set(selected)
    return "NONE" if not s else "RAG" if s == {"sdk"} else "MCP" if s == {"live"} else "HYBRID"


def summarize(rows: list[dict]) -> dict:
    if not rows:
        return {}
    per = defaultdict(list)
    for r in rows:
        per[r["label"]].append(r["exact"])
    per_class = {k: round(sum(v) / len(v), 3) for k, v in per.items()}
    return dict(n=len(rows), exact=round(sum(r["exact"] for r in rows) / len(rows), 3), correct=sum(r["exact"] for r in rows),
                macro=round(sum(per_class.values()) / len(per_class), 3), per_class=per_class,
                route_equiv_correct=sum(r["route_equiv"] == r["route"] for r in rows),
                mean_experts_selected=round(sum(len(r["selected"]) for r in rows) / len(rows), 2),
                mean_experts_executed=round(sum(len(executed_for(r["selected"])) for r in rows) / len(rows), 2))


def _key(model: str, query: str) -> str:
    return hashlib.sha256(f"{model}|{GATE_SYSTEM}|{query}".encode()).hexdigest()


async def _llm_scores(cases: list[dict], gate: Gate, model: str) -> dict[str, dict]:
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    out, dirty = {}, False
    for c in cases:
        k = _key(model, c["query"])
        if k not in cache:
            scores, _ = await gate.llm_scores(c["query"])
            cache[k], dirty = scores, True
        out[c["query"]] = cache[k]
    if dirty:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(cache))
    return out


def evaluate_gates(skip_llm: bool = False) -> dict:
    cases = json.loads(CASES.read_text())
    gate = Gate(OllamaLLM(), use_llm=True)
    scorers = {"heuristic": {c["query"]: gate.heuristic.score(c["query"]) for c in cases}}
    result = {"cases": len(cases), "gold_distribution": {l: sum(c["label"] == l for c in cases) for l in LABELS}}
    if not skip_llm:
        try:
            scorers["llm"] = asyncio.run(_llm_scores(cases, gate, gate.llm.model))
            result["llm_model"] = gate.llm.model
        except (LLMUnavailable, OSError) as exc:
            result["llm_error"] = str(exc)
    from adaptive_router.agents.finetuned_gate import FineTunedScorer
    from adaptive_router.config import settings
    if FineTunedScorer.available(settings.gate_adapter_path):
        import time
        scorer = FineTunedScorer(settings.gate_adapter_path)
        scorer.score("warm up")
        started = time.perf_counter()
        scorers["finetuned"] = {c["query"]: scorer.score(c["query"]) for c in cases}
        result["finetuned_ms_per_query"] = round((time.perf_counter() - started) * 1000 / len(cases), 1)
        result["finetuned_adapter"] = json.loads((Path(settings.gate_adapter_path) / "gate_config.json").read_text())
    groups = {"frozen_28": lambda c: c["split"] == "frozen", "expanded_train": lambda c: c["split"] == "train",
              "expanded_val": lambda c: c["split"] == "val", "expanded_test": lambda c: c["split"] == "test",
              "all": lambda c: True}
    per_case = []
    for name, scores_by_query in scorers.items():
        rows = []
        for c in cases:
            selected = select_experts(scores_by_query[c["query"]])
            rows.append(dict(query=c["query"], label=c["label"], split=c["split"], route=c["route"], gold=c["experts"], selected=selected,
                             exact=set(selected) == set(c["experts"]), route_equiv=route_equiv(selected)))
        result[name] = {g: summarize([r for r, c in zip(rows, cases) if pick(c)]) for g, pick in groups.items()}
        per_case.append((name, rows))
    result["per_case"] = {name: [dict(query=r["query"], gold=r["gold"], selected=r["selected"], exact=r["exact"]) for r in rows] for name, rows in per_case}
    return result
