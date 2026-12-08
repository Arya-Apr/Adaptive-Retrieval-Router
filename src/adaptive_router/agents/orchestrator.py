"""LangGraph workflow: gate -> activated experts (parallel) -> [synthesis] -> judge, with fallbacks at every stage."""
import asyncio
import hashlib
import logging
import time
import uuid
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..caching import AnswerCache, query_hash
from ..config import settings
from ..nlp import NLP_VERSION, Understanding, adjust_gate, reset_focus, set_focus, understand
from ..retrieval import HybridRetriever
from .experts import Expert
from .gating import Gate, executed_for
from .judge import judge
from .types import AskResponse, Citation, ExpertOutput, GateDecision, Usage

log = logging.getLogger("atlas.orchestrator")
GREETING = ("Hello! Ask me about AWS, Google Cloud or Azure: I read each cloud's current official documentation, "
            "and the installed Azure SDK reference too.")


class State(TypedDict, total=False):
    query: str
    user_id: str
    gate: GateDecision
    understanding: Understanding
    outputs: list[ExpertOutput]
    timings: dict[str, float]


class Orchestrator:
    def __init__(self, gate: Gate, experts: dict[str, Expert], retriever: HybridRetriever, *, expert_timeout: float | None = None,
                 answers: AnswerCache | None = None, cloud_router=None, comparator=None):
        self.gate, self.experts, self.retriever, self.answers = gate, experts, retriever, answers
        self.cloud_router = cloud_router  # router.CloudRouter: decides which clouds' documentation to consult
        self.comparator = comparator  # comparator.ComparatorAgent: the same job on the other clouds (optional)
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

    async def _fallback(self, query: str, u: Understanding | None = None) -> tuple[str, list[Citation], list[str]]:
        """Last resort when no expert produced an answer: the best raw retrieval results, clearly labelled.
        The only local index is the installed Azure SDK, so for a question about another cloud it would be a wrong answer, not a fallback."""
        if u is not None and not (u.route or {}).get("sdk_applicable", True):
            names = " and ".join(p["short"] for p in (u.route or {}).get("providers", []) if p.get("searched")) or "those clouds"
            return "", [], [f"No fallback exists for {names}: the only offline index covers the installed Azure SDK"]
        try:
            r = await asyncio.to_thread(self.retriever.retrieve, query, "bm25", 3)
        except Exception:
            return "", [], ["Retrieval fallback also failed"]
        cites = [Citation(id=i, title=h.title, url=h.url, source="azure-sdk", expert="fallback", snippet=h.snippet, score=None)
                 for i, h in enumerate(r.hits, 1)]
        text = "No expert could answer, so these are the closest installed-SDK reference entries: " + \
               ", ".join(f"{c.title} [{c.id}]" for c in cites) if cites else ""
        return text, cites, ["Answered by raw keyword retrieval because every expert failed"]

    def pipeline_id(self) -> str:
        """Hash of everything that determines an answer. It is part of every answer-cache key, so changing the index, the gate, the model,
        the prompts, the fast-path switch or the NLP rules makes every earlier answer unreachable (no manual flush needed)."""
        from . import experts as ex
        parts = [self.retriever.index_id, self.gate.identity(), NLP_VERSION, self.cloud_router.identity() if self.cloud_router else "norouter", self.comparator.identity() if self.comparator else "nocomparator", ex.SDK_SYSTEM, ex.LIVE_SYSTEM, ex.SYNTH_SYSTEM,
                 str(settings.gate_none_threshold), str(settings.gate_second_threshold)]
        for name in sorted(self.experts):
            e = self.experts[name]
            parts.append(f"{name}:{getattr(e.llm, 'model', type(e.llm).__name__)}:{e.use_llm}:{getattr(e, 'fast', False)}")
        return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]

    @staticmethod
    def cache_ttl(resp: AskResponse) -> int | None:
        """Only complete, confident, undegraded answers are worth remembering; anything else is recomputed next time."""
        if resp.degraded or resp.warnings or not resp.experts or not resp.answer.strip() or resp.confidence < 0.35:
            return None
        if resp.comparison and any(c.status not in ("ok", "unavailable") for c in resp.comparison.cards):  # a slow or failed card is retried next time
            return None
        if any(e.status != "ok" or e.mode != "llm" for e in resp.experts):
            return None
        return settings.cache_answer_ttl_s if any(e.expert in ("live", "synthesis") for e in resp.experts) else settings.cache_answer_sdk_ttl_s

    async def ask(self, query: str, user_id: str, providers: list[str] | None = None, compare: bool | None = None) -> AskResponse:
        """Answer cache in front of the guarded pipeline. A repeated question is answered from memory in milliseconds; identical
        concurrent questions share one computation (single-flight)."""
        started = time.perf_counter()
        if self.answers is None or not self.answers.enabled:
            return await self._guarded(query, user_id, providers, compare)
        u = understand(query)
        if u.intent == "chitchat" or len(u.cleaned) < 2:
            return await self._guarded(query, user_id, providers, compare)
        chosen = ",".join(sorted(set(providers or [])))  # the user's cloud selection changes the answer, so it is part of the key
        key = self.answers.cache.key("answer", self.pipeline_id(), chosen, {None: "auto", True: "cmp", False: "nocmp"}[compare], query_hash(u.cleaned))
        box: dict = {}

        async def compute():
            resp = await self._guarded(query, user_id, providers, compare)
            box["resp"] = resp
            return resp.model_dump(mode="json"), self.cache_ttl(resp)
        value, how, age = await self.answers.fetch(key, compute)
        if how == "computed" and "resp" in box:
            return box["resp"]
        total = round((time.perf_counter() - started) * 1000, 1)
        resp = AskResponse.model_validate(value)
        update = {"request_id": str(uuid.uuid4()), "query": query, "latency_ms": total}
        if how == "hit":
            update.update(served_from_cache=True, cache_age_s=round(age, 1), timings_ms={"cache": total, "total": total})
        else:  # joined an identical in-flight request
            update.update(timings_ms={**resp.timings_ms, "shared_wait": total, "total": total})
        return resp.model_copy(update=update)

    def _plan(self, understanding: Understanding, providers: list[str] | None) -> None:
        """Smart routing: decide which clouds to consult and attach the decision to the understanding. Advice only, so it never raises."""
        if self.cloud_router is None:
            return
        try:
            understanding.route = self.cloud_router.route(understanding, providers).as_dict()
        except Exception:
            log.exception("cloud routing failed; falling back to the default")
            understanding.route = None

    async def _guarded(self, query: str, user_id: str, providers: list[str] | None = None, compare: bool | None = None) -> AskResponse:
        """Never raises and never takes longer than ASK_TIMEOUT_S: any failure becomes a degraded answer, not an HTTP 500."""
        started = time.perf_counter()
        understanding = understand(query)
        self._plan(understanding, providers)
        try:
            return await asyncio.wait_for(self._ask(query, user_id, understanding, compare), settings.ask_timeout_s)
        except asyncio.TimeoutError:
            reason = f"the request exceeded the {settings.ask_timeout_s:.0f}s limit"
        except Exception as exc:  # a bug or an outage anywhere in the graph still yields an answer
            log.exception("ask failed")
            reason = f"an internal error occurred ({type(exc).__name__})"
        return await self._emergency(query, understanding, reason, started)

    async def _emergency(self, query: str, u: Understanding, reason: str, started: float) -> AskResponse:
        text, cites, extra = "", [], []
        try:
            text, cites, extra = await asyncio.wait_for(self._fallback(u.search_query or query, u), 10)
        except Exception:
            extra = ["Retrieval fallback also failed"]
        total = round((time.perf_counter() - started) * 1000, 1)
        answer = text or "I could not produce an answer for that question right now. Please try again, or rephrase it."
        gate = GateDecision(scores={}, selected=[], executed=[], method="heuristic", warnings=[])
        return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=[], answer=answer, confidence=0.0, citations=cites,
                           warnings=[f"Degraded answer: {reason}."] + extra, degraded=True, latency_ms=total, understanding=u.as_dict(),
                           timings_ms={"total": total})

    def _plan_comparison(self, understanding: Understanding, compare: bool | None) -> dict | None:
        if self.comparator is None:
            return None
        try:
            return self.comparator.plan(understanding, compare)
        except Exception:
            log.exception("comparison planning failed")
            return None

    async def _compare(self, query: str, understanding: Understanding, plan: dict):
        """The comparator's cards. Never raises: a failure here must not touch the main answer."""
        try:
            return await self.comparator.run(query, understanding, plan)
        except Exception:
            log.exception("comparison failed")
            return None

    async def _ask(self, query: str, user_id: str, understanding: Understanding, compare: bool | None = None) -> AskResponse:
        started = time.perf_counter()
        plan = self._plan_comparison(understanding, compare)
        token = set_focus(understanding)
        cmp_task = None
        try:
            if plan is not None:  # the comparison runs alongside the main pipeline, so it adds the slowest card's time, not the sum
                cmp_task = asyncio.create_task(self._compare(query, understanding, plan))
            state = await self.graph.ainvoke({"query": query, "user_id": user_id, "understanding": understanding})
        except BaseException:
            if cmp_task is not None:
                cmp_task.cancel()
            raise
        finally:
            reset_focus(token)
        comparison = await cmp_task if cmp_task is not None else None
        gate, outputs = state["gate"], state.get("outputs", [])
        warnings = list(gate.warnings)
        timings = dict(state.get("timings", {}))
        if comparison is not None:
            timings["compare"] = comparison.latency_ms  # runs in parallel with the experts: not added to the total
        if not gate.executed:
            total = round((time.perf_counter() - started) * 1000, 1)
            return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=[], answer=GREETING, confidence=1.0,
                               citations=[], warnings=warnings, latency_ms=total, understanding=understanding.as_dict(),
                               timings_ms={**timings, "total": total}, comparison=comparison)
        judge_started = time.perf_counter()
        judged = judge(outputs, gate.executed)
        warnings += [w for w in judged.warnings if w not in warnings]
        answer, confidence, citations, degraded = judged.answer, judged.confidence, judged.citations, False
        if not answer:
            answer, citations, extra = await self._fallback(query, understanding)
            warnings += extra
            if not answer:  # say what happened instead of returning a blank answer
                reasons = [w for o in outputs for w in o.warnings][:2]
                answer = "I could not answer that right now. " + " ".join(r.rstrip(".") + "." for r in reasons) if reasons else "I could not answer that right now. Please try again."
            confidence, degraded = 0.0, True
        degraded = degraded or any(o.status != "ok" for o in outputs) or bool(gate.warnings)
        timings["judge"] = round((time.perf_counter() - judge_started) * 1000, 1)
        total = round((time.perf_counter() - started) * 1000, 1)
        return AskResponse(request_id=str(uuid.uuid4()), query=query, gate=gate, experts=outputs, answer=answer,
                           confidence=confidence, citations=citations, warnings=warnings, degraded=degraded,
                           latency_ms=total, understanding=understanding.as_dict(), timings_ms={**timings, "total": total}, comparison=comparison)
