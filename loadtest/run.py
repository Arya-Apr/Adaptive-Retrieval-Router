"""Load and latency test against a running Atlas server. Reports where the time actually goes.

    # terminal 1 (real Redis + real Qdrant server + Ollama):
    REDIS_URL=redis://localhost:6379/0 QDRANT_URL=http://localhost:6333 TRACE_FILE=.arr/loadtest-traces.jsonl \
        uvicorn adaptive_router.main:app --app-dir src --port 8765
    # terminal 2:
    python loadtest/run.py --base http://localhost:8765 --out loadtest/results.json

Scenarios (each reports throughput, p50/p95/p99 latency, errors):
  ask-cold-c1   /v1/ask, distinct queries, 1 client            -> single-request latency with empty caches
  ask-cold-c4   /v1/ask, distinct queries, 4 clients           -> does concurrency scale, or does something serialise?
  ask-warm-c4   the same queries again, 4 clients              -> what the caches buy (gate + retrieval; expert LLM loops are not cached)
  search-warm   /v1/search, 100 requests, 16 clients           -> the cheap deterministic path
The stage breakdown comes from /v1/metrics (the server's own traces), not from the client, so it separates model time from retrieval time.
"""
import argparse
import asyncio
import json
import random
import statistics
import time
from pathlib import Path

import httpx

CASES = json.loads((Path(__file__).parent.parent / "evaluation" / "routing_cases.json").read_text())


def pct(values, q):
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1) if s else 0.0


async def run(client, path, bodies, concurrency, timeout):
    sem, lat, errors = asyncio.Semaphore(concurrency), [], []

    async def one(body):
        async with sem:
            t = time.perf_counter()
            try:
                r = await client.post(path, json=body, timeout=timeout)
                r.raise_for_status()
                lat.append((time.perf_counter() - t) * 1000)
            except Exception as exc:
                errors.append(f"{type(exc).__name__}: {exc}"[:120])

    wall = time.perf_counter()
    await asyncio.gather(*(one(b) for b in bodies))
    wall = time.perf_counter() - wall
    return dict(requests=len(bodies), concurrency=concurrency, errors=len(errors), error_samples=sorted(set(errors))[:3],
                wall_s=round(wall, 1), throughput_rps=round(len(lat) / wall, 2),
                p50_ms=pct(lat, .5), p95_ms=pct(lat, .95), p99_ms=pct(lat, .99), mean_ms=round(statistics.mean(lat), 1) if lat else 0)


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:8765")
    ap.add_argument("--out", default="loadtest/results.json")
    ap.add_argument("--ask-n", type=int, default=16)
    ap.add_argument("--timeout", type=float, default=180)
    args = ap.parse_args()
    random.seed(7)
    queries = [c["query"] for c in random.sample([c for c in CASES if c["label"] != "none"], args.ask_n)]
    asks = [dict(query=q, user_id="load") for q in queries]
    async with httpx.AsyncClient(base_url=args.base) as client:
        health = (await client.get("/health")).json()
        print("server:", json.dumps({k: health[k] for k in ("agents", "cache")}))
        await client.post("/v1/ask", json=dict(query="warm up the models", user_id="load"), timeout=args.timeout)  # load weights, not measured
        out = {"server": {k: health[k] for k in ("agents", "cache")}, "scenarios": {}}
        for name, path, bodies, c in [("ask-cold-c1", "/v1/ask", asks[: args.ask_n // 2], 1),
                                      ("ask-cold-c4", "/v1/ask", asks[args.ask_n // 2:], 4),
                                      ("ask-warm-c4", "/v1/ask", asks, 4),
                                      ("search-warm", "/v1/search", [dict(query=random.choice(queries), user_id="load") for _ in range(100)], 16)]:
            before = (await client.get("/v1/metrics")).json()
            res = await run(client, path, bodies, c, args.timeout)
            after = (await client.get("/v1/metrics")).json()
            res["cache"] = after["cache"]
            out["scenarios"][name] = res
            print(f"{name:13s} n={res['requests']:3d} c={c:2d} {res['throughput_rps']:6.2f} rps  p50={res['p50_ms']:8.1f}  p95={res['p95_ms']:8.1f}  err={res['errors']}")
        out["traces"] = (await client.get("/v1/metrics")).json()["traces"]
    Path(args.out).write_text(json.dumps(out, indent=1))
    t = out["traces"]
    print("\nserver-side stage latency (ms):")
    for stage, v in t.get("latency_ms", {}).items():
        print(f"  {stage:10s} p50={v['p50']:9.1f} p95={v['p95']:9.1f} mean={v['mean']:9.1f}")
    print("expert time split:", t.get("share_of_expert_time"), "| tokens:", t.get("prompt_tokens"), "+", t.get("completion_tokens"))


asyncio.run(main())
