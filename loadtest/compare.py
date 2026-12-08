"""Sequential latency comparison on a fixed question set. Run once per server configuration, then compare the JSON files.

    python loadtest/compare.py --base http://localhost:8000 --label fast --out loadtest/compare-fast.json
Each question is asked twice: pass 1 shows the uncached path (what the model costs), pass 2 shows the answer cache.
"""
import argparse
import json
import statistics
import time

import httpx

QUESTIONS = [
    "I want to learn about Azure AI, which document should I refer first?",
    "How do I upload a blob with the Python SDK?",
    "What are the latest Azure storage redundancy options?",
    "Compare the Python SDK's credential classes with current Azure authentication guidance",
    "Why does upload_blob raise ResourceExistsError?",
    "Where do I start with Azure Machine Learning?",
]

ap = argparse.ArgumentParser()
ap.add_argument("--base", default="http://localhost:8000")
ap.add_argument("--label", required=True)
ap.add_argument("--out", required=True)
args = ap.parse_args()
out = {"label": args.label, "passes": []}
with httpx.Client(base_url=args.base, timeout=200) as c:
    c.post("/v1/ask", json={"query": "warm up the models please", "user_id": "bench"})
    c.post("/v1/ask", json={"query": "which blob lease apis exist for warmup", "user_id": "bench"})
    for n in (1, 2):
        rows = []
        for q in QUESTIONS:
            t = time.perf_counter()
            r = c.post("/v1/ask", json={"query": q, "user_id": "bench"})
            wall = (time.perf_counter() - t) * 1000
            d = r.json() if r.status_code == 200 else {}
            rows.append(dict(q=q[:58], status=r.status_code, wall_ms=round(wall), cached=d.get("served_from_cache"), degraded=d.get("degraded"),
                             intent=(d.get("understanding") or {}).get("intent"), experts=[e["expert"] for e in d.get("experts", [])],
                             llm_calls=sum(e["usage"]["llm_calls"] for e in d.get("experts", [])), confidence=d.get("confidence")))
            print(f"pass {n} {rows[-1]['wall_ms']:7d} ms  {rows[-1]['status']} cached={rows[-1]['cached']} llm_calls={rows[-1]['llm_calls']} {rows[-1]['experts']}  {q[:50]}")
        w = [r["wall_ms"] for r in rows]
        out["passes"].append(dict(rows=rows, median_ms=round(statistics.median(w)), mean_ms=round(statistics.mean(w)), max_ms=max(w)))
        print(f"  pass {n}: median {statistics.median(w):.0f} ms, mean {statistics.mean(w):.0f} ms, max {max(w)} ms")
json.dump(out, open(args.out, "w"), indent=1)
