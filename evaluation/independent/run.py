"""Independent end-to-end evaluation: ask the running Atlas API each question in questions.json and score what comes back.

  python evaluation/independent/run.py                      # needs the backend on http://localhost:8000 (and, for page text, internet)
  python evaluation/independent/run.py --validate           # check the question file only (schema, duplicates, overlap with the dev sets)
  python evaluation/independent/run.py --only az-01,aw-03   # a few questions
  python evaluation/independent/run.py --cards              # also ask for comparison cards and check those against their sources

Per question it measures: did the router consult the clouds the question needs (and no others, for a single-cloud question); does a cited
source come from the right place; does the answer contain the facts a careful reader would expect; for unanswerable questions, does it say so
instead of inventing; and, for every cited sentence, does the cited page support it (src/adaptive_router/groundedness.py).
Everything is reported per author, so a set written by the system's author is never mixed with one written by someone else.
Run it from the repo root. It does not change any file except evaluation/independent/last_run.json.
"""
import argparse
import asyncio
import json
import math
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

import logging  # noqa: E402

logging.disable(logging.INFO)  # the documentation clients log every MCP session at INFO

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from adaptive_router.groundedness import abstains, check_answer  # noqa: E402

HERE = Path(__file__).parent
KINDS = {"howto", "concept", "troubleshoot", "lookup", "compare", "unanswerable"}
CLOUDS = {"azure", "aws", "gcp"}


# ------------------------------------------------------------------------------------------------------------------- the question file
def tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))


def validate(questions: list[dict]) -> list[str]:
    problems, seen = [], set()
    dev = [c["query"] for f in ("retrieval_cases.json", "routing_cases.json") for c in json.loads((ROOT / "evaluation" / f).read_text(encoding="utf-8"))]
    dev_tokens = [tokens(q) for q in dev]
    for q in questions:
        qid = q.get("id", "?")
        if not q.get("id") or q["id"] in seen:
            problems.append(f"{qid}: missing or duplicate id")
        seen.add(q.get("id"))
        if not isinstance(q.get("query"), str) or len(q["query"].split()) < 4:
            problems.append(f"{qid}: query must be a sentence")
        if q.get("author") not in ("human", "assistant"):
            problems.append(f"{qid}: author must be 'human' or 'assistant'")
        if q.get("kind") not in KINDS:
            problems.append(f"{qid}: kind must be one of {sorted(KINDS)}")
        if not set(q.get("clouds", [])) <= CLOUDS or "clouds" not in q:
            problems.append(f"{qid}: clouds must be a list drawn from {sorted(CLOUDS)} (empty = not scored)")
        if q.get("expect") not in (None, "abstain"):
            problems.append(f"{qid}: expect can only be 'abstain'")
        if any(not isinstance(g, list) or not g for g in q.get("mentions", [])):
            problems.append(f"{qid}: mentions is a list of non-empty lists of alternatives")
        mine = tokens(q.get("query", ""))
        best = max((len(mine & d) / max(len(mine | d), 1) for d in dev_tokens), default=0)
        if best > 0.6:
            problems.append(f"{qid}: too similar ({best:.0%} word overlap) to a question in the development sets; write a fresh one")
    norm = [re.sub(r"\W+", " ", q["query"].lower()).strip() for q in questions if "query" in q]
    if len(set(norm)) != len(norm):
        problems.append("duplicate queries")
    return problems


# ------------------------------------------------------------------------------------------------------------------- asking and fetching
def ask(api: str, query: str, compare: bool, timeout: float) -> dict:
    body = json.dumps({"query": query, "user_id": "independent-eval", "compare": compare}).encode()
    req = urllib.request.Request(f"{api}/v1/ask", data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


class Pages:
    """Text of the cited pages, fetched once through the same documentation clients Atlas uses; the citation's snippet is the fallback."""

    def __init__(self):
        from adaptive_router.docs import DocsHub
        self.hub, self.memo = DocsHub.from_settings(None), {}

    async def text(self, url: str, snippet: str) -> str:
        if url not in self.memo:
            try:
                self.memo[url] = await asyncio.wait_for(self.hub.fetch(url), 60)
            except Exception:
                self.memo[url] = ""
        return f"{snippet}\n{self.memo[url]}"


async def score(q: dict, d: dict, pages: Pages) -> dict:
    answer, cites = d["answer"], d["citations"]
    searched = set(((d.get("understanding") or {}).get("route") or {}).get("search", []))
    want = set(q.get("clouds", []))
    row = {"id": q["id"], "author": q["author"], "kind": q["kind"], "query": q["query"], "answer": answer, "latency_s": d["latency_ms"] / 1000,
           "cached": d.get("served_from_cache", False), "degraded": d.get("degraded", False), "searched": sorted(searched), "warnings": d.get("warnings", [])}
    if want:
        row["route_ok"] = want <= searched and (q.get("only", True) is False or searched == want)
    if q.get("sources"):
        row["source_ok"] = any(all(s.lower() in c["url"].lower() for s in q["sources"]) for c in cites)
    if q.get("mentions"):
        low = answer.lower()
        row["mentions_ok"] = all(any(a.lower() in low for a in group) for group in q["mentions"])
    row["abstained"] = abstains(answer)
    texts = await asyncio.gather(*(pages.text(c["url"], c.get("snippet", "")) for c in cites))
    rep = check_answer(answer, {c["id"]: t for c, t in zip(cites, texts)})
    if q.get("expect") == "abstain":  # a clean "I don't know": it says so AND asserts nothing its sources do not back
        row["abstain_ok"] = row["abstained"] and rep.count("unsupported") + rep.count("dangling") == 0
    row["grounded"] = rep.as_dict()
    row["n_citations"] = len(cites)
    return row


# ------------------------------------------------------------------------------------------------------------------- numbers
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - m) / d, (c + m) / d)


def rate(rows: list[dict], key: str) -> dict | None:
    vals = [r[key] for r in rows if r.get(key) is not None]
    if not vals:
        return None
    k, n = sum(bool(v) for v in vals), len(vals)
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": k / n, "ci95": [round(lo, 3), round(hi, 3)]}


def summarize(rows: list[dict]) -> dict:
    out = {"questions": len(rows)}
    for key in ("route_ok", "source_ok", "mentions_ok", "abstain_ok"):
        out[key] = rate(rows, key)
    answered = [r for r in rows if r.get("abstain_ok") is None]  # questions that have an answer to give
    out["wrongly_abstained"] = rate([{"x": r["abstained"]} for r in answered], "x")
    g = [r["grounded"] for r in rows]
    checked = sum(x["supported"] + x["unsupported"] + x["dangling"] for x in g)
    sup = sum(x["supported"] for x in g)
    full = [x["fully_supported"] for x in g if x["fully_supported"] is not None]
    out["claims_supported"] = {"k": sup, "n": checked, "rate": sup / checked if checked else None, "ci95": [round(v, 3) for v in wilson(sup, checked)]}
    out["answers_fully_supported"] = {"k": sum(full), "n": len(full), "rate": sum(full) / len(full) if full else None, "ci95": [round(v, 3) for v in wilson(sum(full), len(full))]}
    out["unverifiable_claims"] = sum(x["unverifiable"] for x in g)
    out["uncited_sentences"] = sum(x["uncited_sentences"] for x in g)
    lat = sorted(r["latency_s"] for r in rows if not r["cached"])
    out["latency_s"] = {"p50": round(statistics.median(lat), 1), "p95": round(lat[min(len(lat) - 1, int(0.95 * len(lat)))], 1), "uncached_n": len(lat)} if lat else None
    out["degraded"] = sum(r["degraded"] for r in rows)
    return out


def fmt(r: dict | None) -> str:
    if not r or r.get("rate") is None:
        return "   n/a"
    return f"{r['rate']:.0%} ({r['k']}/{r['n']}, 95% CI {r['ci95'][0]:.0%} to {r['ci95'][1]:.0%})"


def report(rows: list[dict]) -> None:
    groups = {"ALL": rows}
    for a in ("human", "assistant"):
        groups[f"author={a}"] = [r for r in rows if r["author"] == a]
    for name, rs in groups.items():
        if not rs:
            print(f"\n== {name}: no questions yet" + ("  <- add some to get the independent number (see evaluation/independent/README.md)" if name == "author=human" else ""))
            continue
        s = summarize(rs)
        print(f"\n== {name}: {s['questions']} questions")
        print(f"   router consulted the right clouds : {fmt(s['route_ok'])}")
        print(f"   a cited source from the right place: {fmt(s['source_ok'])}")
        print(f"   answer has the expected facts      : {fmt(s['mentions_ok'])}")
        print(f"   unanswerable: said so, no invention: {fmt(s['abstain_ok'])}")
        print(f"   wrongly said 'I don't know'        : {fmt(s['wrongly_abstained'])}")
        print(f"   cited sentences backed by source   : {fmt(s['claims_supported'])}")
        print(f"   answers with no unbacked sentence  : {fmt(s['answers_fully_supported'])}")
        print(f"   uncited factual sentences: {s['uncited_sentences']}   unverifiable claims: {s['unverifiable_claims']}   degraded answers: {s['degraded']}   latency: {s['latency_s']}")
    kinds = defaultdict(list)
    for r in rows:
        kinds[r["kind"]].append(r)
    print("\n-- by kind (mentions / sources / backed sentences)")
    for k, rs in sorted(kinds.items()):
        s = summarize(rs)
        cs = s["claims_supported"]
        print(f"   {k:13} n={len(rs):2}  mentions {fmt(s['mentions_ok'])[:5]:>6}  sources {fmt(s['source_ok'])[:5]:>6}  backed {('%.0f%%' % (100 * cs['rate'])) if cs['rate'] is not None else 'n/a':>5}")
    bad = [(r["id"], c) for r in rows for c in r["grounded"]["unsupported_claims"]]
    if bad:
        print(f"\n-- {len(bad)} unbacked sentence(s) (read these: some are real inventions, some are fair paraphrases the check cannot see)")
        for qid, c in bad[:15]:
            print(f"   {qid}: {c['text'][:150]}\n        -> {c['reason'][:150]}")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--questions", default=str(HERE / "questions.json"))
    ap.add_argument("--only", default="")
    ap.add_argument("--cards", action="store_true", help="also request comparison cards and check each card against its own sources")
    ap.add_argument("--validate", action="store_true")
    ap.add_argument("--timeout", type=float, default=240)
    ap.add_argument("--out", default=str(HERE / "last_run.json"))
    args = ap.parse_args()
    questions = json.loads(Path(args.questions).read_text(encoding="utf-8"))
    problems = validate(questions)
    by_author = defaultdict(int)
    for q in questions:
        by_author[q.get("author")] += 1
    print(f"{len(questions)} questions {dict(by_author)}; problems: {len(problems)}")
    for p in problems:
        print("  -", p)
    if problems or args.validate:
        raise SystemExit(1 if problems else 0)
    if args.only:
        questions = [q for q in questions if q["id"] in args.only.split(",")]
    pages, rows = Pages(), []
    for i, q in enumerate(questions, 1):
        started = time.time()
        try:
            d = ask(args.api, q["query"], args.cards, args.timeout)
        except Exception as exc:
            print(f"[{i}/{len(questions)}] {q['id']}: FAILED {type(exc).__name__}: {exc}")
            rows.append({"id": q["id"], "author": q["author"], "kind": q["kind"], "query": q["query"], "answer": "", "latency_s": 0.0, "cached": False, "degraded": True,
                         "searched": [], "warnings": [str(exc)[:200]], "abstained": False, "n_citations": 0,
                         "grounded": {"claims": 0, "supported": 0, "unsupported": 0, "dangling": 0, "unverifiable": 0, "vacuous": 0, "supported_rate": None, "fully_supported": None,
                                      "uncited_sentences": 0, "unsupported_claims": []}, "error": True})
            continue
        row = await score(q, d, pages)
        if args.cards and d.get("comparison"):
            cards = []
            for card in d["comparison"]["cards"]:
                texts = await asyncio.gather(*(pages.text(c["url"], c.get("snippet", "")) for c in card["citations"]))
                rep = check_answer(card["answer"], {c["id"]: t for c, t in zip(card["citations"], texts)})
                cards.append({"provider": card["provider"], "status": card["status"], **rep.as_dict()})
            row["cards"] = cards
        rows.append(row)
        flags = "".join(f"{k[0]}{'+' if row.get(k) else '-'} " for k in ("route_ok", "source_ok", "mentions_ok", "abstain_ok") if k in row)
        g = row["grounded"]
        print(f"[{i}/{len(questions)}] {q['id']:6} {time.time() - started:5.1f}s {flags:12} backed {g['supported']}/{g['supported'] + g['unsupported'] + g['dangling']}  {q['query'][:60]}")
    report(rows)
    if args.cards:
        cs = [c for r in rows for c in r.get("cards", []) if c["status"] == "ok"]
        k, n = sum(c["supported"] for c in cs), sum(c["supported"] + c["unsupported"] + c["dangling"] for c in cs)
        print(f"\n-- comparison cards: {len(cs)} ok cards, {k}/{n} cited sentences backed by their source" if n else "\n-- comparison cards: none checked")
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip()
    except Exception:
        sha = ""
    summary = {"when": time.strftime("%Y-%m-%d %H:%M"), "commit": sha, "api": args.api, "cards": args.cards, "note": "LLM output varies run to run; read the per-question rows, not only the totals.",
               "all": summarize(rows), "by_author": {a: summarize([r for r in rows if r["author"] == a]) for a in ("human", "assistant") if any(r["author"] == a for r in rows)}}
    Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {args.out}")


if __name__ == "__main__":
    asyncio.run(main())
