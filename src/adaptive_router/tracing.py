"""Structured per-request tracing and rolling metrics.

One trace per /v1/ask request: which experts activated, wall time per stage, time spent in the model vs in tools, token counts and a
cost estimate. Traces hold a hash of the query, never its text (unless TRACE_LOG_QUERIES=true), so they are safe to ship to a log
aggregator. They go to (1) the `atlas.trace` logger as one JSON line, (2) an in-memory ring buffer served by /v1/traces, and
(3) optionally a JSONL file.
"""
import hashlib
import json
import logging
import statistics
import threading
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path

from .agents.types import AskResponse
from . import metrics
from .config import settings

log = logging.getLogger("atlas.trace")


def _ms(steps, kind: str) -> float:
    return round(sum(s.ms for s in steps if s.kind == kind), 1)


def build_trace(resp: AskResponse, query: str | None = None) -> dict:
    experts = []
    for e in resp.experts:
        experts.append(dict(expert=e.expert, status=e.status, mode=e.mode, latency_ms=e.latency_ms, confidence=e.confidence,
                            llm_calls=e.usage.llm_calls, prompt_tokens=e.usage.prompt_tokens, completion_tokens=e.usage.completion_tokens,
                            llm_ms=_ms(e.steps, "llm"), tool_ms=_ms(e.steps, "tool"),
                            tools=[s.name for s in e.steps if s.kind == "tool"], citations=len(e.citations)))
    for c in (resp.comparison.cards if resp.comparison else []):  # the comparator's cards are real model calls too
        experts.append(dict(expert=f"compare:{c.provider}", status=c.status, mode=c.mode, latency_ms=c.latency_ms, confidence=c.confidence,
                            llm_calls=c.usage.llm_calls, prompt_tokens=c.usage.prompt_tokens, completion_tokens=c.usage.completion_tokens,
                            llm_ms=c.llm_ms, tool_ms=round(max(0.0, c.latency_ms - c.llm_ms), 1), tools=["search", "fetch"] if c.citations else [],
                            citations=len(c.citations)))
    # A cache hit replays the original answer, including its recorded usage, but made no model calls itself: do not count them twice.
    usage = [] if resp.served_from_cache else [resp.gate.usage] + [e.usage for e in resp.experts] + [c.usage for c in (resp.comparison.cards if resp.comparison else [])]
    prompt, completion = sum(u.prompt_tokens for u in usage), sum(u.completion_tokens for u in usage)
    llm_ms = 0.0 if resp.served_from_cache else round(sum(e["llm_ms"] for e in experts) + (resp.gate.latency_ms if resp.gate.method == "llm" else 0), 1)
    trace = dict(
        request_id=resp.request_id, ts=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        query_sha=hashlib.sha256(resp.query.encode()).hexdigest()[:16], query_chars=len(resp.query),
        gate=dict(method=resp.gate.method, scores=resp.gate.scores, selected=resp.gate.selected, executed=resp.gate.executed,
                  latency_ms=resp.gate.latency_ms, cached=resp.gate.cached),
        intent=(resp.understanding or {}).get("intent"), nlp_adjusted=resp.gate.adjusted or None, typo_fixes=len((resp.understanding or {}).get("corrections", [])),
        stages_ms=resp.timings_ms, experts=experts, llm_calls=sum(u.llm_calls for u in usage),
        prompt_tokens=prompt, completion_tokens=completion, llm_seconds=round(llm_ms / 1000, 2),
        # Local Ollama costs no money; the price knobs exist so the same accounting works if the agent LLM becomes a paid API.
        cost_usd=round((prompt * settings.cost_per_1k_prompt_tokens + completion * settings.cost_per_1k_completion_tokens) / 1000, 6),
        degraded=resp.degraded, warnings=len(resp.warnings), confidence=resp.confidence, citations=len(resp.citations))
    if settings.trace_log_queries and query is not None:
        trace["query"] = query
    return trace


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return round(s[min(len(s) - 1, int(q * len(s)))], 1)


class TraceStore:
    def __init__(self, capacity: int = 500, path: str = ""):
        self.buffer: deque[dict] = deque(maxlen=capacity)
        self.path = Path(path) if path else None
        self.lock = threading.Lock()

    def record(self, resp: AskResponse, query: str | None = None) -> dict:
        trace = build_trace(resp, query)
        with self.lock:
            self.buffer.append(trace)
        log.info(json.dumps(trace, separators=(",", ":")))
        metrics.observe_trace(trace)  # same dict, so /metrics and /v1/metrics agree; fail-soft inside
        if self.path:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(trace) + "\n")
            except OSError:  # tracing must never break a request
                log.warning("could not write trace file %s", self.path)
        return trace

    def recent(self, limit: int = 50) -> list[dict]:
        with self.lock:
            return list(self.buffer)[-limit:][::-1]

    def get(self, request_id: str) -> dict | None:
        with self.lock:
            return next((t for t in self.buffer if t["request_id"] == request_id), None)

    def summary(self) -> dict:
        with self.lock:
            traces = list(self.buffer)
        if not traces:
            return {"requests": 0}
        stage = lambda name: [t["stages_ms"][name] for t in traces if name in t["stages_ms"]]
        activations = Counter(e["expert"] for t in traces for e in t["experts"])
        return dict(
            requests=len(traces), degraded=sum(t["degraded"] for t in traces),
            latency_ms={name: dict(n=len(v), p50=_pct(v, .5), p95=_pct(v, .95), mean=round(statistics.mean(v), 1))
                        for name in ("total", "gate", "experts", "synthesis", "judge") if (v := stage(name))},
            gate_methods=dict(Counter(t["gate"]["method"] for t in traces)), gate_cache_hits=sum(t["gate"]["cached"] for t in traces),
            expert_activations=dict(activations), mean_experts_executed=round(statistics.mean(len(t["gate"]["executed"]) for t in traces), 2),
            llm_calls=sum(t["llm_calls"] for t in traces), prompt_tokens=sum(t["prompt_tokens"] for t in traces),
            completion_tokens=sum(t["completion_tokens"] for t in traces), llm_seconds=round(sum(t["llm_seconds"] for t in traces), 1),
            cost_usd=round(sum(t["cost_usd"] for t in traces), 6),
            share_of_expert_time=dict(
                llm=round(sum(e["llm_ms"] for t in traces for e in t["experts"]), 1),
                tools=round(sum(e["tool_ms"] for t in traces for e in t["experts"]), 1)))
