"""The comparator agent: shows how the same job is done on the OTHER clouds.

A question about Amazon SQS gets, besides the normal answer, one card each for Azure (Service Bus) and Google Cloud (Pub/Sub): the equivalent service,
a short how-to written from that cloud's own documentation, and its own sources. It runs IN PARALLEL with the normal pipeline, so the added wall time is
the slowest card, not the sum; it does add model calls (one per card) and documentation searches.

What it decides, deterministically and without a model call:
  * whether to run: automatically for a how-to / learning / lookup question about one cloud or no cloud, when the service is in the concept map
    (providers.CONCEPTS); never for small talk, troubleshooting, "latest" or code-reference questions; on request (compare=true) for any mapped question;
    never when the caller says compare=false, or when the user hand-picked clouds and did not ask for a comparison;
  * which clouds get a card: every cloud except the one(s) the question is about (all clouds for a cloud-neutral question or a comparison).
Each card is independent and bounded: one failing, slow or unconfigured cloud (a docs source that is not configured) produces a card that says so; it never
breaks the main answer or the other cards."""
import asyncio
import logging
import time

from ..config import settings
from ..docs import DocsUnavailable
from ..nlp import Understanding, rank_learn_results
from ..providers import CONCEPTS_VERSION, PROVIDERS, find_concept, scope_query
from .experts import Evidence, clamp, first_sentence
from .llm import LLM, LLMUnavailable
from .types import CompareCard, Comparison, Usage

log = logging.getLogger("atlas.comparator")
COMPARATOR_VERSION = "comparator-1"
PAGE_CHARS = 3500
AUTO_INTENTS = {"learn", "howto", "lookup", "compare"}  # troubleshooting, "latest" and code-reference questions are about one product, not a choice

CARD_SYSTEM = """You are the Comparator. The user asked about {asked}.
Explain how the same job is done on {provider} with {service}, using ONLY the documentation page you are given.
In at most 4 short sentences: say which {service} concept corresponds, say how to do the job (name the key call, command or setting if the page shows one),
and cite the page like [1]. If the page does not cover the job, say what it covers instead. Do not describe other clouds' products."""


class ComparatorAgent:
    def __init__(self, llm: LLM, hub, *, use_llm: bool = True, card_timeout: float = 45.0):
        self.llm, self.hub, self.use_llm, self.card_timeout = llm, hub, use_llm, card_timeout

    def identity(self) -> str:
        """Part of the answer-cache identity: a change to the prompt, the concept map or the model makes earlier answers unreachable."""
        return "|".join([COMPARATOR_VERSION, CONCEPTS_VERSION, CARD_SYSTEM, str(getattr(self.llm, "model", type(self.llm).__name__)), str(self.use_llm)])

    # ---- decide ------------------------------------------------------------------------------------------------------------------
    def plan(self, u: Understanding, compare: bool | None = None) -> dict | None:
        """None = do not compare. Otherwise {concept, asked, services, targets, trigger, note}. Cheap, deterministic, never raises."""
        if compare is False or u.intent == "chitchat":
            return None
        requested = compare is True
        route = u.route or {}
        mode = route.get("mode", "all")
        if not requested and (u.intent not in AUTO_INTENTS or mode in ("chosen", "compare")):
            return None  # chosen clouds: the user narrowed the question on purpose; compare: the main answer is already a comparison
        concept = find_concept(u.topics)
        if concept is None:
            if not requested:
                return None
            return {"concept": "", "asked": [], "services": {}, "targets": [], "trigger": "requested",
                    "note": "I have no service mapping for this question, so there is nothing to line up across clouds. Name a service (for example SQS, Blob Storage or BigQuery)."}
        covered = [p["id"] for p in route.get("providers", []) if p.get("searched")] if mode in ("single", "chosen") else []
        services = {pid: concept["services"][pid] for pid in PROVIDERS if pid in concept["services"]}  # one fixed order everywhere: Azure, AWS, Google Cloud
        targets = [(pid, svc) for pid, svc in services.items() if pid not in covered]
        if not targets:
            return None
        asked = [{"provider": pid, "service": svc} for pid, svc in concept["matched"] if pid]
        return {"concept": concept["label"], "asked": asked, "services": services, "targets": targets,
                "notes": concept.get("notes", {}), "trigger": "requested" if requested else "auto", "note": ""}

    # ---- act ---------------------------------------------------------------------------------------------------------------------
    async def run(self, query: str, u: Understanding, plan: dict) -> Comparison:
        started = time.perf_counter()
        base = dict(concept=plan["concept"], asked=plan["asked"], services=plan["services"], trigger=plan["trigger"], note=plan.get("note", ""))
        if not plan["targets"]:
            return Comparison(**base, latency_ms=0.0)
        asked_text = " and ".join(f"{a['service']} on {PROVIDERS[a['provider']].short}" for a in plan["asked"]) or f"{plan['concept'].lower()}"
        try:
            cards = await asyncio.gather(*(self._guard(pid, svc, query, u, asked_text, plan) for pid, svc in plan["targets"]))
        except Exception:  # defensive: _guard already converts everything, but a comparison must never raise
            log.exception("comparison failed")
            return Comparison(**{**base, "note": "The comparison failed unexpectedly."}, latency_ms=round((time.perf_counter() - started) * 1000, 1))
        return Comparison(**base, cards=list(cards), latency_ms=round((time.perf_counter() - started) * 1000, 1))

    async def _guard(self, pid, service, query, u, asked_text, plan) -> CompareCard:
        started = time.perf_counter()
        p = PROVIDERS[pid]
        card = dict(provider=pid, provider_name=p.name, service=service, note=plan.get("notes", {}).get(pid, ""))
        try:
            return await asyncio.wait_for(self._card(card, pid, service, query, u, asked_text), self.card_timeout)
        except asyncio.TimeoutError:
            return CompareCard(**card, status="timeout", latency_ms=round((time.perf_counter() - started) * 1000, 1),
                               warnings=[f"{p.short} took longer than {self.card_timeout:.0f}s"])
        except Exception as exc:
            log.exception("comparison card failed")
            return CompareCard(**card, status="error", latency_ms=round((time.perf_counter() - started) * 1000, 1),
                               warnings=[f"{p.short} card failed ({type(exc).__name__})"])

    async def _card(self, card: dict, pid: str, service: str, query: str, u: Understanding, asked_text: str) -> CompareCard:
        started = time.perf_counter()
        p = PROVIDERS[pid]
        ms = lambda: round((time.perf_counter() - started) * 1000, 1)  # noqa: E731
        client = getattr(self.hub, "clients", {}).get(pid)
        if client is not None and not client.configured():  # a setting, not a failure: say what to do and move on
            return CompareCard(**card, status="unavailable", latency_ms=ms(), warnings=[client.not_configured_reason()])
        search_q = scope_query(u.search_query or query, pid, [service], False, True)
        try:
            hits = await self.hub.search(search_q, [p.docs_source], "agent")
        except DocsUnavailable as exc:
            return CompareCard(**card, status="error", query=search_q, latency_ms=ms(), warnings=[str(exc) or f"{p.docs_label} is unavailable"])
        ev = Evidence("compare")
        for h in rank_learn_results(hits, u.intent)[:3]:
            ev.add(h.title, h.url, p.docs_source, h.snippet, None)
        if not ev.items:
            return CompareCard(**card, status="error", query=search_q, latency_ms=ms(), warnings=[f"{p.docs_label} returned nothing for this"])
        top, page, warnings, usage, text, mode, llm_ms = ev.items[0], "", [], Usage(), "", "llm", 0.0
        try:
            page = " ".join((await self.hub.fetch(top.url)).split())[:PAGE_CHARS]
        except DocsUnavailable:
            warnings.append("page fetch failed; summarized the search results only")
        if self.use_llm and page:
            try:
                llm_started = time.perf_counter()
                res = await self.llm.chat(
                    [{"role": "system", "content": CARD_SYSTEM.format(asked=asked_text, provider=p.name, service=service)},
                     {"role": "user", "content": f"Question: {query}\n\nPage [{top.id}] {top.title}:\n{page}\n\nAnswer for {p.short} {service}, citing [{top.id}]."}],
                    timeout=settings.expert_timeout_s, max_tokens=settings.expert_max_tokens)
                usage.add(Usage(llm_calls=1, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens))
                text = res.content.strip()
                llm_ms = round((time.perf_counter() - llm_started) * 1000, 1)
            except LLMUnavailable as exc:
                warnings.append(f"LLM unavailable ({exc}); returned search results without summarizing")
        if not text:
            mode = "deterministic"
            text = " ".join(f"{c.title}: {first_sentence(c.snippet)} [{c.id}]" for c in ev.items[:2])
        grounded = bool(ev.cited(text))
        conf = clamp(0.35 + 0.25 * bool(page) + 0.25 * grounded + 0.1 * (len(ev.items) >= 3))
        if mode == "deterministic":
            conf = clamp(conf * 0.7)
        return CompareCard(**card, status="ok" if mode == "llm" and not warnings else "degraded", mode=mode, answer=text, confidence=conf,
                           citations=ev.cited(text) or ev.items[:1], usage=usage, latency_ms=ms(), llm_ms=llm_ms, warnings=warnings, query=search_q)
