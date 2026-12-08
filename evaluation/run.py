"""Run from repository root:  python evaluation/run.py

Routing and the frozen 12-query retrieval check are unchanged from the original harness (same keys in `summary`),
so numbers stay comparable with the committed baseline. On top of that this reports, per retrieval strategy:
  recall@5  fraction of queries with an acceptable target symbol in the top 5
  MRR@10    mean reciprocal rank of the best-ranked acceptable target (0 if outside the top 10)
on (a) the frozen developer-authored 12 and (b) the expanded 108-query set (evaluation/retrieval_cases.json),
which is also reported by split and by query style. Latency is measured end to end per query, warm.
"""
import json
import os
import re
import sqlite3
import statistics
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

os.environ.setdefault("QDRANT_PATH", ".arr/qdrant-eval")  # embedded Qdrant locks its folder: don't collide with the dev server
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
sys.path.insert(0, str(Path(__file__).parent))
from expert_eval import evaluate_gates  # noqa: E402
from adaptive_router.catalog import Catalog, SEARCH, STOP  # noqa: E402
from adaptive_router.retrieval import STRATEGIES, HybridRetriever  # noqa: E402
from adaptive_router.routing import AzureRouter  # noqa: E402

folder = Path(__file__).parent
SKIP_LLM = "--skip-llm" in sys.argv
STRATEGY_ROWS = ("title_only", *STRATEGIES)
cases = json.loads((folder / "cases.json").read_text())
expanded = json.loads((folder / "retrieval_cases.json").read_text())
catalog = Catalog()
size = catalog.build()
retriever = HybridRetriever(catalog)
build = retriever.build()
if not build["dense_ready"]:
    sys.exit(f"vector index unavailable, cannot evaluate dense strategies: {build.get('error')}")

symbols = {d.symbol for d in retriever.docs.values()}
for case in expanded:
    missing = [t for t in case["targets"] if t not in symbols]
    assert not missing, f"unknown target symbol(s) {missing} in {case['query']!r}"


def title_only(db, query: str) -> list[str]:
    words = [w for w in dict.fromkeys(re.findall(r"[a-z0-9]+", query.lower())) if w not in STOP]
    title_query = "{symbol name_terms} : (" + " OR ".join(f'"{w}"' for w in words) + ")"
    return [r[0] for r in db.execute(SEARCH, (title_query,))]


def ranked_symbols(db, query: str, strategy: str) -> tuple[list[str], float]:
    if strategy == "title_only":
        return title_only(db, query), 0.0
    r = retriever.retrieve(query, strategy, k=10)
    assert r.effective == strategy and not r.degraded, f"{strategy} degraded: {r.degraded}"
    return [h.title for h in r.hits], r.timings_ms["total"]


def best_rank(ranked: list[str], targets: list[str]) -> int | None:
    found = [ranked.index(t) + 1 for t in targets if t in ranked[:10]]
    return min(found) if found else None


def summarize(ranks: list[int | None]) -> dict:
    n = len(ranks)
    return dict(n=n, recall_at_5=round(sum(0 < (r or 99) <= 5 for r in ranks) / n, 3),
                hits_at_5=sum(0 < (r or 99) <= 5 for r in ranks),
                mrr_at_10=round(sum(1 / r for r in ranks if r) / n, 3))


with closing(sqlite3.connect(catalog.path)) as db:
    # ---- routing + frozen retrieval (original harness semantics) --------------------------------------------------
    results = []
    for expected, query, *target in cases:
        predicted = AzureRouter().decide(query).route.value
        row = dict(query=query, expected=expected, predicted=predicted)
        if target:
            ranked = [hit.title for hit in catalog.lookup(query)]
            titles = title_only(db, query)
            row.update(target=target[0], full_rank=ranked.index(target[0]) + 1 if target[0] in ranked else None,
                       title_rank=titles.index(target[0]) + 1 if target[0] in titles else None)
        results.append(row)
    local = [r for r in results if "target" in r]
    summary = dict(entries=size, routing_queries=len(results), routing_correct=sum(r["expected"] == r["predicted"] for r in results),
                   always_rag_correct=sum(r["expected"] == "RAG" for r in results), retrieval_queries=len(local))
    for method in ("full_rank", "title_rank"):
        summary[method + "_hit_at_5"] = sum(0 < (r[method] or 100) <= 5 for r in local)
        summary[method + "_mrr_at_10"] = round(sum(1 / r[method] for r in local if r[method]) / len(local), 3)

    # ---- per-strategy retrieval ----------------------------------------------------------------------------------
    for s in STRATEGIES:  # warm every model/cache so the first query does not pollute latency
        retriever.retrieve("warm up query", s, k=10)
    frozen_ranks: dict[str, list] = {s: [] for s in STRATEGY_ROWS}
    for row in local:
        for s in STRATEGY_ROWS:
            ranked, _ = ranked_symbols(db, row["query"], s)
            row.setdefault("ranks", {})[s] = best_rank(ranked, [row["target"]])
            frozen_ranks[s].append(row["ranks"][s])
    exp_ranks: dict[str, list] = {s: [] for s in STRATEGY_ROWS}
    latency: dict[str, list[float]] = defaultdict(list)
    for case in expanded:
        case["ranks"] = {}
        for s in STRATEGY_ROWS:
            ranked, ms = ranked_symbols(db, case["query"], s)
            case["ranks"][s] = best_rank(ranked, case["targets"])
            exp_ranks[s].append(case["ranks"][s])
            if s != "title_only":
                latency[s].append(ms)

retrieval = {"frozen_12": {s: summarize(v) for s, v in frozen_ranks.items()},
             "expanded_all": {s: summarize(v) for s, v in exp_ranks.items()}}
for part in ("train", "val", "test"):
    retrieval[f"expanded_{part}"] = {s: summarize([c["ranks"][s] for c in expanded if c["split"] == part]) for s in STRATEGY_ROWS}
for style in sorted({c["style"] for c in expanded}):
    retrieval[f"expanded_style_{style}"] = {s: summarize([c["ranks"][s] for c in expanded if c["style"] == style]) for s in STRATEGY_ROWS}
latency_ms = {s: dict(mean=round(statistics.mean(v), 1), p95=round(sorted(v)[int(.95 * len(v)) - 1], 1)) for s, v in latency.items()}

selection = evaluate_gates(skip_llm=SKIP_LLM)
previous = json.loads((folder / "results.json").read_text()).get("expert_selection", {}) if (folder / "results.json").exists() else {}
for key in ("llm", "finetuned"):  # a run without Ollama / without the adapter must not erase the committed numbers
    if key not in selection and key in previous:
        selection[key], selection[key + "_carried_over"] = previous[key], True
        selection["per_case"][key] = previous.get("per_case", {}).get(key, [])
        for extra in ("llm_model", "finetuned_adapter", "finetuned_ms_per_query"):
            if extra.startswith(key) and extra in previous:
                selection[extra] = previous[extra]

out = dict(summary=summary, expert_selection=selection, retrieval=retrieval, latency_ms=latency_ms,
           models=dict(embedding=retriever.embedder.model_name, reranker=retriever.reranker.model_name, pool=retriever.pool),
           cases=results, expanded_cases=[dict(query=c["query"], targets=c["targets"], split=c["split"], style=c["style"], ranks=c["ranks"]) for c in expanded])
(folder / "results.json").write_text(json.dumps(out, indent=2) + "\n")
retriever.close()

print(json.dumps(summary))
if selection.get("llm_error"):
    print("\nLLM gate NOT evaluated:", selection["llm_error"])
for gname in ("heuristic", "llm", "finetuned"):
    if gname not in selection:
        continue
    print(f"\nexpert selection, {gname} gate" + ("  [carried over from a previous run]" if selection.get(gname + "_carried_over") else ""))
    print(f"  {'group':16s} {'n':>4s} {'exact':>7s} {'macro':>7s} {'route-eq':>9s} {'avg sel':>8s}")
    for g, m in selection[gname].items():
        print(f"  {g:16s} {m['n']:>4d} {m['exact']:>7.3f} {m['macro']:>7.3f} {m['route_equiv_correct']:>5d}/{m['n']:<3d} {m['mean_experts_selected']:>8.2f}")
for part in ("frozen_12", "expanded_all", "expanded_train", "expanded_val", "expanded_test"):
    print(f"\n{part}  (n={retrieval[part]['bm25']['n']})")
    print(f"  {'strategy':14s} {'recall@5':>9s} {'MRR@10':>8s} {'mean ms':>9s} {'p95 ms':>8s}")
    for s in STRATEGY_ROWS:
        m = retrieval[part][s]
        lat = latency_ms.get(s, {})
        print(f"  {s:14s} {m['hits_at_5']:>3d}/{m['n']:<3d}{m['recall_at_5']:>5.3f} {m['mrr_at_10']:>8.3f} {lat.get('mean', ''):>9} {lat.get('p95', ''):>8}")
