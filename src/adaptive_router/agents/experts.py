"""The three expert agents. Each owns its tools and its own reasoning loop.

Common contract, `run(...) -> ExpertOutput`:
  * Citations are built from evidence the tools actually returned. The model only writes `[n]` markers, and markers that
    do not name real evidence are dropped, so an expert cannot invent a source.
  * Confidence is computed from that evidence (retrieval relevance, verification, grounding), not self-reported by the model.
    It is a documented heuristic, not a calibrated probability.
  * If the LLM is unavailable the expert still answers deterministically from its tools (status "degraded").
"""
import asyncio
import math
import re
import time

from ..config import settings
from ..docs import DocsUnavailable as LearnUnavailable
from ..providers import PROVIDERS, scope_query
from ..nlp import current_focus, rank_learn_results
from ..retrieval import HybridRetriever
from .llm import LLM, LLMUnavailable
from .loop import Tool, run_loop
from .sdk_tools import describe, inspect_symbol
from .types import Citation, ExpertOutput, Step, Usage

REF = re.compile(r"\[(\d+)\]")
sigmoid = lambda x: 1 / (1 + math.exp(-x))


def clamp(x: float) -> float:
    return round(max(0.0, min(1.0, x)), 3)


class Evidence:
    """Numbered, de-duplicated sources an expert has seen. The only place citations come from."""
    def __init__(self, expert: str):
        self.expert, self.items = expert, []

    def add(self, title: str, url: str, source: str, snippet: str, score: float | None = None, rank: int | None = None) -> int:
        for c in self.items:
            if c.url == url:
                return c.id
        self.items.append(Citation(id=len(self.items) + 1, title=title, url=url, source=source, expert=self.expert,
                                   snippet=snippet, score=score, rank=rank))
        return len(self.items)

    def cited(self, text: str) -> list[Citation]:
        wanted = {int(n) for n in REF.findall(text)}
        return [c for c in self.items if c.id in wanted]


def first_sentence(text: str, limit: int = 220) -> str:
    flat = " ".join(text.split())
    cut = re.split(r"(?<=[.!?])\s", flat, maxsplit=1)[0]
    return cut[:limit]


def focused(query: str, system: str) -> tuple[str, str, str]:
    """Apply the NLP layer's understanding (if the orchestrator set one) -> (user message, system prompt, search query)."""
    f = current_focus()
    if f is None or f.intent == "chitchat":
        return query, system, query
    msg = query if not f.search_query or f.search_query == query else f"{query}\n\n(Suggested search query: {f.search_query})"
    return msg, (system + "\n" + f.answer_hint if f.answer_hint else system), f.search_query or query


class Expert:
    name = "expert"

    def __init__(self, llm: LLM, *, use_llm: bool = True, loop_timeout: float = 25.0, max_steps: int = 4, fast: bool = False):
        self.llm, self.use_llm, self.loop_timeout, self.max_steps, self.fast = llm, use_llm, loop_timeout, max_steps, fast

    async def _ask_model(self, system: str, user: str, steps: list, usage, name: str) -> str:
        """One bounded model call (the fast path's only one): record it as a step and add its tokens to the usage."""
        started = time.perf_counter()
        res = await self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content": user}],
                                  timeout=self.loop_timeout, max_tokens=settings.expert_max_tokens)
        usage.add(Usage(llm_calls=1, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens))
        steps.append(Step(kind="llm", name=name, detail=res.content[:120], ms=round((time.perf_counter() - started) * 1000, 1)))
        return res.content

    async def _timed(self, fn, *args) -> ExpertOutput:
        started = time.perf_counter()
        out = await fn(*args)
        out.latency_ms = round((time.perf_counter() - started) * 1000, 1)
        return out


# ------------------------------------------------------------------------------------------------ SDK expert
SDK_SYSTEM = """You are the SDK Expert for the installed Azure Python SDK (azure-identity, azure-storage-blob).
Work in this order: call search_sdk with a short search phrase, pick the best symbol, call inspect_sdk on it to verify it
exists in the installed package, then answer in at most 3 sentences. Cite evidence with its number like [1].
Never recommend a symbol that inspect_sdk reports as NOT FOUND, and never invent symbols. If nothing fits, say so."""
SDK_FAST_SYSTEM = """You are the SDK Expert for the installed Azure Python SDK. Using ONLY the verified candidates provided, answer in at most
3 sentences and cite evidence with its number like [1]. Never recommend a symbol marked NOT FOUND and never invent symbols.
If no candidate fits, say so."""


class SDKExpert(Expert):
    name = "sdk"

    def __init__(self, llm: LLM, retriever: HybridRetriever, **kw):
        super().__init__(llm, **kw)
        self.retriever = retriever

    async def run(self, query: str, upstream=None) -> ExpertOutput:
        return await self._timed(self._run, query)

    async def _run(self, query: str) -> ExpertOutput:
        ev, verified = Evidence(self.name), {}
        warnings: list[str] = []
        user_msg, system, search_q = focused(query, SDK_SYSTEM)

        async def search_sdk(query: str) -> str:
            r = await asyncio.to_thread(self.retriever.retrieve, query, None, 5)
            warnings.extend(w for w in r.degraded if w not in warnings)
            lines = []
            for hit in r.hits:
                rel = hit.metadata.get("rerank_score")
                n = ev.add(hit.title, hit.url, "azure-sdk", hit.snippet, sigmoid(rel) if rel is not None else None)
                lines.append(f"[{n}] {hit.title} (v{hit.metadata['version']}): {first_sentence(hit.snippet, 200)}")
            return "\n".join(lines) or "no results"

        async def inspect_sdk(symbol: str) -> str:
            info = await asyncio.to_thread(inspect_symbol, symbol)
            verified[symbol] = info
            return describe(info)

        tools = [Tool("search_sdk", "Search the installed Azure SDK reference by meaning. Returns numbered symbols.",
                      {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}, search_sdk),
                 Tool("inspect_sdk", "Check that a symbol like 'BlobClient.upload_blob' exists in the installed SDK and get its signature.",
                      {"type": "object", "properties": {"symbol": {"type": "string"}}, "required": ["symbol"]}, inspect_sdk)]
        mode, steps, usage, text = "llm", [], Usage(), ""
        if self.use_llm:
            try:
                if self.fast:  # search + verify deterministically, then ONE model call to write the answer
                    t0 = time.perf_counter()
                    await search_sdk(search_q)
                    steps.append(Step(kind="tool", name="search_sdk", detail=search_q, ms=round((time.perf_counter() - t0) * 1000, 1)))
                    top = ev.items[:2]
                    if top:
                        t0 = time.perf_counter()
                        described = await asyncio.gather(*(inspect_sdk(c.title) for c in top))
                        steps.append(Step(kind="tool", name="inspect_sdk", detail=", ".join(c.title for c in top),
                                          ms=round((time.perf_counter() - t0) * 1000, 1)))
                        cands = "\n".join(f"[{c.id}] {c.title}: {d} | {first_sentence(c.snippet, 200)}" for c, d in zip(top, described))
                        text = await self._ask_model(SDK_FAST_SYSTEM + system[len(SDK_SYSTEM):],  # system = SDK_SYSTEM [+ "\n" + NLP hint]
                                                     f"Question: {query}\n\nVerified candidates:\n{cands}", steps, usage, "answer")
                else:
                    res = await run_loop(self.llm, system, user_msg, tools, max_steps=self.max_steps, timeout=self.loop_timeout)
                    steps, usage, text = res.steps, res.usage, res.text
            except LLMUnavailable as exc:
                warnings.append(f"LLM unavailable ({exc}); answered from retrieval only")
                mode = "deterministic"
        else:
            mode = "deterministic"
        if mode == "deterministic" or not ev.items or not text.strip():
            if not ev.items:
                await search_sdk(search_q)
            top = ev.items[0] if ev.items else None
            if top:
                await inspect_sdk(top.title)
                info = verified[top.title]
                text = (f"`{top.title}{info.get('signature', '')}`: {first_sentence(top.snippet)} [{top.id}]" if info["exists"]
                        else f"{top.title} matched the query but is not present in the installed SDK.")
                others = [f"{c.title} [{c.id}]" for c in ev.items[1:3]]
                if others:
                    text += " Also relevant: " + ", ".join(others) + "."
            mode = "deterministic"
        # Verification is enforced here, not left to the model: every cited symbol is checked against the installed SDK.
        cited = ev.cited(text) or ev.items[:1]
        for c in cited:
            if c.title not in verified:
                steps.append(Step(kind="tool", name="inspect_sdk", detail=f"auto-verify {c.title}"))
                verified[c.title] = await asyncio.to_thread(inspect_symbol, c.title)
        bad = [c.title for c in cited if not verified[c.title]["exists"]]
        cited = [c for c in cited if c.title not in bad]
        if bad:
            warnings.append("dropped unverifiable symbol(s): " + ", ".join(bad))
        deprecated = [c.title for c in cited if verified[c.title].get("deprecated")]
        if deprecated:
            warnings.append("deprecated in the installed SDK: " + ", ".join(deprecated))
        relevance = max((c.score for c in cited if c.score is not None), default=0.5)
        verification = 1.0 if cited else 0.0
        confidence = clamp((0.65 * relevance + 0.35 * verification) * (1.0 if ev.cited(text) else 0.6) * (0.7 if deprecated else 1.0))
        if not cited:
            confidence = 0.0
        return ExpertOutput(expert=self.name, status="ok" if mode == "llm" else "degraded", mode=mode, answer=text,
                            confidence=confidence, citations=cited, steps=steps, usage=usage, warnings=warnings)


# ------------------------------------------------------------------------------------------------ Live docs expert
def live_system(labels: list[str]) -> str:
    many = len(labels) > 1
    names = " and ".join(labels)
    return (f"You are the Live Docs Expert for current {names}.\n"
            "Call search_learn with a short query, then you MUST call fetch_page with the number of the best result and read the page.\n"
            + ("Results come from several clouds and are tagged with their provider. Answer for EACH cloud asked about, keeping them separate,\n"
               "then say in one sentence how they differ. Use at most 6 sentences, citing evidence like [1]. " if many else
               "Then answer in at most 4 sentences using only what you read, citing evidence like [1]. ")
            + "If the pages do not answer the question, say so plainly.")


LIVE_SYSTEM = live_system(["Microsoft Learn documentation"])
PAGE_CHARS = 5000
PER_CLOUD_HITS = {1: 5, 2: 3, 3: 2}  # how many results each consulted cloud contributes, by number of clouds


def _route_sources() -> list[tuple[str, str, str]]:
    """(provider id, citation source, doc label) for each cloud the smart router chose; Azure only when no router decided."""
    route = (current_focus().route if current_focus() else None) or {}
    ids = [i for i in route.get("search", []) if i in PROVIDERS] or ["azure"]
    return [(i, PROVIDERS[i].docs_source, PROVIDERS[i].docs_label) for i in ids]


class LiveDocsExpert(Expert):
    name = "live"

    def __init__(self, llm: LLM, learn, **kw):
        super().__init__(llm, **kw)
        self.learn = learn  # a DocsHub (or any object with search/fetch)

    async def run(self, query: str, upstream=None) -> ExpertOutput:
        return await self._timed(self._run, query)

    async def _run(self, query: str) -> ExpertOutput:
        ev, fetched = Evidence(self.name), set()
        warnings: list[str] = []
        clouds = _route_sources()
        sources = [s for _, s, _ in clouds]
        labels = [label for _, _, label in clouds]
        short = {PROVIDERS[i].docs_source: PROVIDERS[i].short for i, _, _ in clouds}
        user_msg, system, search_q = focused(query, live_system(labels))
        intent = (current_focus().intent if current_focus() else "")
        per_cloud = PER_CLOUD_HITS.get(len(clouds), 2)

        async def search_learn(query: str) -> str:
            focus = current_focus()
            asked = [scope_query(query, pid, focus.topics if focus else [], bool(focus and focus.cross_cloud), len(clouds) > 1) for pid, _, _ in clouds]
            outcomes = await asyncio.gather(*(self.learn.search(q, [s], "agent") for q, s in zip(asked, sources)), return_exceptions=True)
            failed = [(s, o) for s, o in zip(sources, outcomes) if isinstance(o, BaseException)]
            for s, o in failed:
                if not isinstance(o, LearnUnavailable):
                    raise o
            if failed and len(failed) == len(sources):
                raise failed[0][1]
            for s, o in failed:  # some clouds answered, one did not: say so rather than silently answer from fewer
                msg = f"{short[s]}: {o}" if str(o) else f"{labels[sources.index(s)]} is unavailable"
                if msg not in warnings:
                    warnings.append(msg)
            lines = []
            for s, o in zip(sources, outcomes):
                if isinstance(o, BaseException):
                    continue
                for position, h in enumerate(rank_learn_results(o, intent)[:per_cloud], start=1):  # learning questions: official overviews before forum threads
                    n = ev.add(h.title, h.url, s, h.snippet, None, position)
                    tag = f"({short[s]}) " if len(clouds) > 1 else ""
                    lines.append(f"[{n}] {tag}{h.title}: {first_sentence(h.snippet, 220)}")
            return "\n".join(lines) or "no results"

        async def fetch_page(id: int) -> str:
            item = next((c for c in ev.items if c.id == int(id)), None)
            if item is None:  # ids only: the model can never make this tool fetch an arbitrary URL
                return f"error: no search result numbered {id}"
            page = await self.learn.fetch(item.url)
            fetched.add(item.id)
            item.snippet = " ".join(page.split())[:600]
            return " ".join(page.split())[:PAGE_CHARS]

        tools = [Tool("search_learn", f"Search current {' and '.join(labels)}. Returns numbered results.",
                      {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}, search_learn),
                 Tool("fetch_page", "Read the full page of search result number `id`.",
                      {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}, fetch_page)]
        mode, steps, usage, text = "llm", [], Usage(), ""
        try:
            if self.use_llm:
                try:
                    if self.fast:  # search + read the top page of each cloud deterministically, then ONE model call to summarize
                        t0 = time.perf_counter()
                        await search_learn(search_q)
                        steps.append(Step(kind="tool", name="search_learn", detail=search_q, ms=round((time.perf_counter() - t0) * 1000, 1)))
                        if ev.items:
                            text = await self._read_top_pages(query, ev, fetch_page, steps, usage, warnings, system, sources, short)
                    else:
                        res = await run_loop(self.llm, system, user_msg, tools, max_steps=self.max_steps, timeout=self.loop_timeout)
                        steps, usage, text = res.steps, res.usage, res.text
                    if not self.fast and ev.items and not fetched:  # the model skipped the read step: do it for it, then summarize the real page
                        text = await self._read_top_pages(query, ev, fetch_page, steps, usage, warnings, system, sources, short) or text
                except LLMUnavailable as exc:
                    warnings.append(f"LLM unavailable ({exc}); returned search results without summarizing")
                    mode = "deterministic"
            else:
                mode = "deterministic"
            if not ev.items:
                await search_learn(search_q)
        except LearnUnavailable as exc:
            reason = str(exc) or f"{' and '.join(labels)} is unavailable. Live results could not be retrieved."
            return ExpertOutput(expert=self.name, status="error", answer="", confidence=0.0, steps=steps, usage=usage,
                                warnings=[reason])
        if mode == "deterministic" or not text.strip():
            mode = "deterministic"
            top = _spread(ev.items, sources, 3)
            text = " ".join(f"{c.title}: {first_sentence(c.snippet)} [{c.id}]" for c in top) if top else ""
        cited = ev.cited(text) or ev.items[:1]
        grounded = bool(ev.cited(text))
        confidence = 0.0 if not ev.items else clamp(0.35 + 0.25 * bool(fetched) + 0.25 * grounded + 0.1 * (len(ev.items) >= 3))
        if mode == "deterministic":
            confidence = clamp(confidence * 0.7)
        return ExpertOutput(expert=self.name, status="ok" if mode == "llm" else "degraded", mode=mode, answer=text,
                            confidence=confidence, citations=cited if ev.items else [], steps=steps, usage=usage, warnings=warnings)

    async def _read_top_pages(self, query, ev, fetch_page, steps, usage, warnings, system, sources, short) -> str:
        """Read the best page of each consulted cloud (in parallel), then ask the model once about all of them."""
        tops = _spread(ev.items, sources, 1)
        started = time.perf_counter()
        pages = await asyncio.gather(*(fetch_page(t.id) for t in tops), return_exceptions=True)
        good = []
        for t, p in zip(tops, pages):
            if isinstance(p, BaseException):
                if not isinstance(p, LearnUnavailable):
                    raise p
                warnings.append("page fetch failed; summarized search results only" if len(tops) == 1 else
                                f"{short.get(t.source, t.source)} page fetch failed; summarized its search results only")
            else:
                good.append((t, p))
                steps.append(Step(kind="tool", name="fetch_page", detail=f"auto-fetch [{t.id}] {t.title}",
                                  ms=round((time.perf_counter() - started) * 1000, 1)))
        if not good:
            return ""
        many = len(sources) > 1
        body = "\n\n".join(f"Page [{t.id}]{' (' + short.get(t.source, t.source) + ')' if many else ''} {t.title}:\n{p[: PAGE_CHARS // len(good)]}" for t, p in good)
        llm_started = time.perf_counter()
        res = await self.llm.chat([{"role": "system", "content": system}, {"role": "user", "content":
                                  f"Question: {query}\n\n{body}\n\nAnswer using {'these pages' if many else 'this page'}, citing "
                                  + ", ".join(f"[{t.id}]" for t, _ in good) + "."}],
                                  timeout=self.loop_timeout, max_tokens=settings.expert_max_tokens)
        usage.add(Usage(llm_calls=1, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens))
        steps.append(Step(kind="llm", name="summarize_page", detail=res.content[:120], ms=round((time.perf_counter() - llm_started) * 1000, 1)))
        return res.content


def _spread(items, sources, per_source):
    """The first `per_source` evidence items of each consulted cloud, in the router's cloud order."""
    out = []
    for s in sources:
        out += [c for c in items if c.source == s][:per_source]
    return out or items[:per_source]


# ------------------------------------------------------------------------------------------------ Synthesis expert
SYNTH_SYSTEM = """You are the Synthesis Expert. You compare what the user's INSTALLED Azure SDK provides with what
CURRENT Microsoft documentation says, using only the numbered evidence. Use read_evidence to read an item in full.
Write: one sentence on the installed SDK, one on the current docs, then one on agreement or differences. Cite every claim
like [2]. If one side has no evidence, say that side could not be checked instead of guessing."""


class SynthesisExpert(Expert):
    name = "synthesis"

    async def run(self, query: str, upstream: dict[str, ExpertOutput | None] | None = None) -> ExpertOutput:
        return await self._timed(self._run, query, upstream or {})

    async def _run(self, query: str, upstream: dict[str, ExpertOutput | None]) -> ExpertOutput:
        ev = Evidence(self.name)
        warnings, origin = [], {}
        sides = {k: v for k, v in upstream.items() if v is not None and v.usable}
        for key in ("sdk", "live"):
            if key not in sides:
                warnings.append(f"{'Installed SDK' if key == 'sdk' else 'Microsoft Learn'} evidence unavailable; comparison is one-sided")
            else:
                for c in sides[key].citations:
                    origin[ev.add(c.title, c.url, c.source, c.snippet, c.score, c.rank)] = key
        if not ev.items:
            return ExpertOutput(expert=self.name, status="error", warnings=warnings + ["no evidence to compare"])

        async def read_evidence(id: int) -> str:
            item = next((c for c in ev.items if c.id == int(id)), None)
            return f"[{item.id}] {item.title} ({origin[item.id]}): {item.snippet}" if item else f"error: no evidence numbered {id}"

        menu = "\n".join(f"[{c.id}] ({origin[c.id]}) {c.title}: {first_sentence(c.snippet, 200)}" for c in ev.items)
        prompt = f"Question: {query}\n\nInstalled SDK findings: {sides['sdk'].answer if 'sdk' in sides else '(none)'}\n" \
                 f"Current docs findings: {sides['live'].answer if 'live' in sides else '(none)'}\n\nEvidence:\n{menu}"
        tools = [Tool("read_evidence", "Read evidence item `id` in full.",
                      {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}, read_evidence)]
        mode, steps, usage, text = "llm", [], Usage(), ""
        if self.use_llm:
            try:
                if self.fast:  # both sides' findings are already in the prompt: one model call, no tool loop
                    text = await self._ask_model(SYNTH_SYSTEM, prompt, steps, usage, "compare")
                else:
                    res = await run_loop(self.llm, SYNTH_SYSTEM, prompt, tools, max_steps=3, timeout=self.loop_timeout)
                    steps, usage, text = res.steps, res.usage, res.text
            except LLMUnavailable as exc:
                warnings.append(f"LLM unavailable ({exc}); presented both sides without comparing")
                mode = "deterministic"
        else:
            mode = "deterministic"
        sdk_ids = [i for i, k in origin.items() if k == "sdk"]
        live_ids = [i for i, k in origin.items() if k == "live"]
        if mode == "deterministic" or not text.strip():
            mode = "deterministic"

            def remap(key: str) -> str:
                # Upstream answers number their own evidence from 1; rewrite [n] to this expert's numbering.
                local = {c.id: ev.add(c.title, c.url, c.source, c.snippet, c.score, c.rank) for c in sides[key].citations}
                return " ".join(REF.sub(lambda m: f"[{local.get(int(m.group(1)), m.group(1))}]", sides[key].answer).split())
            text = ("Installed SDK: " + (remap("sdk") if "sdk" in sides else "not checked") + "\n\n"
                    + "Current docs: " + (remap("live") if "live" in sides else "not checked"))
        cited = ev.cited(text) or ev.items
        floor = min(s.confidence for s in sides.values())
        confidence = clamp(floor * (0.9 if mode == "llm" else 0.7) * (1.0 if len(sides) == 2 else 0.7))
        return ExpertOutput(expert=self.name, status="ok" if mode == "llm" else "degraded", mode=mode, answer=text,
                            confidence=confidence, citations=cited, steps=steps, usage=usage, warnings=warnings)
