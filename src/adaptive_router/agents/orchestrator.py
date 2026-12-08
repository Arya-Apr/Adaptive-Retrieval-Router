"""LangGraph workflow: gate -> activated experts (parallel) -> [synthesis] -> judge, with fallbacks at every stage."""
import asyncio
import logging
import time
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..config import settings
from ..nlp import Understanding, adjust_gate, reset_focus, set_focus, understand
from ..retrieval import HybridRetriever
from .experts import Expert
from .gating import Gate, executed_for
from .judge import judge
from .types import AskResponse, Citation, ExpertOutput, GateDecision, Usage

log = logging.getLogger("atlas.orchestrator")
GREETING = "Hello! Ask me about the installed Azure SDK or current Microsoft Learn guidance."


class State(TypedDict, total=False):
    query: str
    user_id: str
    gate: GateDecision
    understanding: Understanding
    outputs: list[ExpertOutput]
    timings: dict[str, float]


class Orchestrator:
    def __init__(self, gate: Gate, experts: dict[str, Expert], retriever: HybridRetriever, *, expert_timeout: float | None = None):
        self.gate, self.experts, self.retriever = gate, experts, retriever
        self.expert_timeout = expert_timeout or settings.expert_timeout_s
        graph = StateGraph(State)
        graph.add_node("gate", self._gate)
        graph.add_node("first_stage", self._first_stage)
        graph.add_node("synthesize", self._synthesize)
        graph.add_edge(START, "gate")
        graph.add_edge("gate", "first_stage")
        graph.add_conditional_edges("first_stage", lambda s: "synthesize" if "synthesis" in s["gate"].executed else END,
                                    {"synthesize": "synthesize", END: END})
        graph.add_edge("synthesize", END)
        self.graph = graph.compile()

    async def _safe(self, name: str, query: str, upstream=None) -> ExpertOutput:
        """Run one expert under a timeout; an exception or timeout becomes an ExpertOutput, never a failed request."""
        started = time.perf_counter()
        try:
            return await asyncio.wait_for(self.experts[name].run(query, upstream), self.expert_timeout)
        except asyncio.TimeoutError:
            return ExpertOutput(expert=name, status="timeout", latency_ms=round((time.perf_counter() - started) * 1000, 1),
                                warnings=[f"{name} expert timed out after {self.expert_timeout:.0f}s"])
        except Exception as exc:
            return ExpertOutput(expert=name, status="error", latency_ms=round((time.perf_counter() - started) * 1000, 1),
                                warnings=[f"{name} expert failed ({type(exc).__name__})"])

    async def _gate(self, state: State):
        started = time.perf_counter()
        decision = await self.gate.decide(state["query"])
        selected, note = adjust_gate(decision.selected, decision.executed, state["understanding"])
        if note:  # the NLP safety net overrides the gate; the response says so
            decision = decision.model_copy(update={"selected": selected, "executed": executed_for(selected), "adjusted": note})
        return {"gate": decision, "timings": {"gate": round((time.perf_counter() - started) * 1000, 1)}}

    async def _first_stage(self, state: State):
        started = time.perf_counter()
        names = [e for e in state["gate"].executed if e in ("sdk", "live")]
        outputs = list(await asyncio.gather(*(self._safe(n, state["query"]) for n in names)))
        return {"outputs": outputs, "timings": {**state["timings"], "experts": round((time.perf_counter() - started) * 1000, 1)}}

    async def _synthesize(self, state: State):
        started = time.perf_counter()
        upstream = {o.expert: o for o in state["outputs"]}
        out = await self._safe("synthesis", state["query"], upstream)
        return {"outputs": state["outputs"] + [out], "timings": {**state["timings"], "synthesis": round((time.perf_counter() - started) * 1000, 1)}}

    async def _fallback(self, query: str) -> tuple[str, list[Citation], list[str]]:
        """Last resort when no expert produced an answer: the best raw retrieval results, clearly labelled."""
        try:
            r = await asyncio.to_thread(self.retriever.retrieve, query, "bm25", 3)
        except Exception:
            return "", [], ["Retrieval fallback also failed"]
        cites = [Citation(id=i, title=h.title, url=h.url, source="azure-sdk", expert="fallback", snippet=h.snippet, score=None)
                 for i, h in enumerate(r.hits, 1)]
        text = "No expert could answer, so these are the closest installed-SDK reference entries: " + \
               ", ".join(f"{c.title} [{c.id}]" for c in cites) if cites else ""
        return text, cites, ["Answered by raw keyword retrieval because every expert failed"]

    async def ask(self, query: str, user_id: str) -> AskResponse:
        """Never raises and never takes longer than ASK_TIMEOUT_S: any failure becomes a degraded answer, not an HTTP 500."""
        started = time.perf_counter()
        understanding = understand(query)
        try:
            return await asyncio.wait_for(self._ask(query, user_id, understanding), settings.ask_timeout_s)
        except asyncio.TimeoutError:
            reason = f"the request exceeded the {settings.ask_timeout_s:.0f}s limit"
        except Exception as exc:  # a bug or an outage anywhere in the graph still yields an answer
            log.exception("ask failed")
            reason = f"an internal error occurred ({type(exc).__name__})"
        return await self._emergency(query, understanding, reason, started)

    async def _emergency(self, query: str, u: Understanding, reason: str, started: float) -> AskResponse:
        text, cites, extra = "", [], []
        try:
            text, cites, extra = await asyncio.wait_for(self._fallback(u.search_query or query), 10)
        except Exception:
            extra = ["Retrieval fallback also failed"]
        total = round((time.perf_counter() - started) * 1000, 1)
        answer = text or "I could not produce an answer for that question right now. Please try again, or rephrase it."
        gate = GateDecision(scores={}, selected=[], executed=[], method="heuristic", warnings=[])
        return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=[], answer=answer, confidence=0.0, citations=cites,
                           warnings=[f"Degraded answer: {reason}."] + extra, degraded=True, latency_ms=total, understanding=u.as_dict(),
                           timings_ms={"total": total})

    async def _ask(self, query: str, user_id: str, understanding: Understanding) -> AskResponse:
        started = time.perf_counter()
        token = set_focus(understanding)
        try:
            state = await self.graph.ainvoke({"query": query, "user_id": user_id, "understanding": understanding})
        finally:
            reset_focus(token)
        gate, outputs = state["gate"], state.get("outputs", [])
        warnings = list(gate.warnings)
        timings = dict(state.get("timings", {}))
        if not gate.executed:
            total = round((time.perf_counter() - started) * 1000, 1)
            return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=[], answer=GREETING, confidence=1.0,
                               citations=[], warnings=warnings, latency_ms=total, understanding=understanding.as_dict(),
                               timings_ms={**timings, "total": total})
        judge_started = time.perf_counter()
        judged = judge(outputs, gate.executed)
        warnings += [w for w in judged.warnings if w not in warnings]
        answer, confidence, citations, degraded = judged.answer, judged.confidence, judged.citations, False
        if not answer:
            answer, citations, extra = await self._fallback(query)
            warnings += extra
            confidence, degraded = 0.0, True
        degraded = degraded or any(o.status != "ok" for o in outputs) or bool(gate.warnings)
        timings["judge"] = round((time.perf_counter() - judge_started) * 1000, 1)
        total = round((time.perf_counter() - started) * 1000, 1)
        return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=outputs, answer=answer,
                           confidence=confidence, citations=citations, warnings=warnings, degraded=degraded,
                           latency_ms=total, understanding=understanding.as_dict(), timings_ms={**timings, "total": total})
