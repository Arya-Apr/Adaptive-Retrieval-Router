"""Fail if routing accuracy, expert-selection accuracy or retrieval quality dropped below the committed baseline.

    python evaluation/run.py [--skip-llm]            # writes evaluation/results.json
    python evaluation/check_regression.py            # compares it with evaluation/baseline.json, exit 1 on any regression
    python evaluation/check_regression.py --strict   # also fail when a baseline metric could not be measured or is stale
    python evaluation/check_regression.py --update-baseline   # deliberately accept the current results as the new baseline

Quality metrics only: latency is noisy on shared hardware and is covered by loadtest/. Each metric has a tolerance (absolute); the
retrieval and gate numbers are deterministic, so the tolerances only absorb floating-point rounding.
A metric that was not re-measured in this run (the Ollama or fine-tuned gate on a machine without them) is reported as SKIPPED, never
as passed, and `--strict` turns that into a failure.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
RETRIEVAL_STRATEGIES = ("bm25", "dense", "hybrid", "hybrid_rerank")
RETRIEVAL_GROUPS = ("frozen_12", "expanded_all", "expanded_val", "expanded_test")
GATES = ("heuristic", "llm", "finetuned")
GATE_GROUPS = ("frozen_28", "expanded_val", "expanded_test")


def specs() -> list[dict]:
    """Every guarded metric: a name, where it lives in results.json, a tolerance, and the gate that must have measured it."""
    out = [dict(name="routing: correct decisions (28, original router)", path=["summary", "routing_correct"], tol=0),
           dict(name="retrieval: frozen hit@5 (original BM25 path)", path=["summary", "full_rank_hit_at_5"], tol=0),
           dict(name="retrieval: frozen MRR@10 (original BM25 path)", path=["summary", "full_rank_mrr_at_10"], tol=0.001)]
    for s in RETRIEVAL_STRATEGIES:
        for g in RETRIEVAL_GROUPS:
            for m in ("recall_at_5", "mrr_at_10"):
                out.append(dict(name=f"retrieval: {s} {g} {m}", path=["retrieval", g, s, m], tol=0.002))
    for gate in GATES:
        for g in GATE_GROUPS:
            out.append(dict(name=f"expert selection: {gate} gate {g} exact", path=["expert_selection", gate, g, "exact"], tol=0.005, gate=gate))
    return out


def dig(data: dict, path: list[str]):
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    return data


def compare(results: dict, baseline: dict, strict: bool = False) -> tuple[list[dict], bool]:
    rows, failed = [], False
    for spec in specs():
        name = spec["name"]
        base = baseline.get("metrics", {}).get(name)
        if base is None:
            continue  # not part of this baseline
        cur = dig(results, spec["path"])
        gate = spec.get("gate")
        stale = bool(gate and results.get("expert_selection", {}).get(f"{gate}_carried_over"))
        if cur is None or stale:
            status = "SKIPPED (stale: carried over from an earlier run)" if stale else "SKIPPED (not measured in this run)"
            failed |= strict
        elif cur < base - spec["tol"]:
            status, failed = "REGRESSION", True
        else:
            status = "ok" if cur <= base + spec["tol"] else "improved"
        rows.append(dict(name=name, baseline=base, current=cur, status=status))
    return rows, failed


def build_baseline(results: dict) -> dict:
    metrics = {}
    for spec in specs():
        value = dig(results, spec["path"])
        if value is not None and not (spec.get("gate") and results["expert_selection"].get(f"{spec['gate']}_carried_over")):
            metrics[spec["name"]] = value
    return {"note": "Accepted quality floor. Regenerate only deliberately: check_regression.py --update-baseline", "metrics": metrics}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(HERE / "results.json"))
    ap.add_argument("--baseline", default=str(HERE / "baseline.json"))
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--update-baseline", action="store_true")
    args = ap.parse_args(argv)
    results = json.loads(Path(args.results).read_text())
    if args.update_baseline:
        Path(args.baseline).write_text(json.dumps(build_baseline(results), indent=1) + "\n")
        print(f"baseline updated: {len(json.loads(Path(args.baseline).read_text())['metrics'])} metrics")
        return 0
    rows, failed = compare(results, json.loads(Path(args.baseline).read_text()), args.strict)
    width = max(len(r["name"]) for r in rows)
    for r in rows:
        if r["status"] != "ok":
            cur = "n/a" if r["current"] is None else f"{r['current']:.3f}"
            print(f"{r['status'].split(' ')[0]:10s} {r['name']:{width}s} baseline {r['baseline']:.3f} -> {cur}   {r['status'] if r['status'].startswith('SKIPPED') else ''}")
    counts = {k: sum(r["status"].startswith(k) for r in rows) for k in ("ok", "improved", "REGRESSION", "SKIPPED")}
    print(f"\n{len(rows)} metrics: {counts['ok']} ok, {counts['improved']} improved, {counts['REGRESSION']} regressed, {counts['SKIPPED']} skipped"
          + ("   -> FAIL" if failed else "   -> PASS"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
