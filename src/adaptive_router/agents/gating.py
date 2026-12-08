"""Sparse expert gating: score every expert, activate only the top one or two.

The gate is the "router" of the agent-level mixture of experts. `LLMGate` is the Phase 2 classifier (prompted, scores are the
model's own estimates, not calibrated probabilities); Phase 3 replaces it with a fine-tuned model behind the same interface.
`HeuristicGate` (the original regex router plus a comparison cue) is both the baseline and the fallback when the LLM is down.
"""
import asyncio
import json
import re
import time

from ..config import settings
from ..routing import AzureRouter
from .llm import LLM, LLMUnavailable
from .types import EXPERTS, GateDecision, Usage

COMPARE = re.compile(r"\b(compare|contrast|differ\w*|against|match(?:es)?|consistent|align\w*|agree\w*|versus|vs\.?|verify)\b", re.I)

GATE_SCHEMA = {"type": "object", "properties": {e: {"type": "number"} for e in EXPERTS}, "required": list(EXPERTS)}

# Hand-written, and disjoint from every query in evaluation/routing_cases.json (tests/test_gating.py enforces that).
EXAMPLES = [
    ("Which class should I use to authenticate with a client secret?", {"sdk": .9, "live": .1, "synthesis": 0}),
    ("Show me how to stream a blob download to a file", {"sdk": .9, "live": .1, "synthesis": 0}),
    ("What does Azure charge for cool storage reads in the current price list?", {"sdk": .05, "live": .9, "synthesis": 0}),
    ("Which regions support Azure Storage object replication right now?", {"sdk": .05, "live": .9, "synthesis": 0}),
    ("What is the Python method that sets a blob tag, and how many tags does the service allow today?", {"sdk": .8, "live": .8, "synthesis": .1}),
    ("Give me the SDK call for acquiring a lease plus Microsoft's documented lease durations", {"sdk": .8, "live": .8, "synthesis": .1}),
    ("Compare my installed BlobClient.upload_blob with the current documentation", {"sdk": .5, "live": .5, "synthesis": .9}),
    ("Is the SDK's DeviceCodeCredential consistent with what the newest docs describe?", {"sdk": .5, "live": .5, "synthesis": .9}),
    ("thanks, bye", {"sdk": 0, "live": 0, "synthesis": 0}),
    ("hey, how is it going?", {"sdk": 0, "live": 0, "synthesis": 0}),
]
GATE_SYSTEM = (
    "You route a user message about the Azure Python SDK to expert agents. Score each expert from 0 to 1 for how needed it is.\n"
    "- sdk: the INSTALLED Python SDK: which class/method/credential to use, signatures, what a symbol does.\n"
    "- live: CURRENT Microsoft Learn documentation: pricing, limits, regions, release notes, guidance, how Azure services work.\n"
    "- synthesis: ONLY when the user asks to COMPARE, CHECK or CONTRAST the installed SDK against the current documentation.\n"
    "A question needing both facts but not a comparison scores sdk and live high and synthesis low.\n"
    "Greetings, thanks and chit-chat score 0 for every expert. Reply with JSON only.\n\nExamples:\n"
    + "\n".join(f"Message: {q}\n{json.dumps(s)}" for q, s in EXAMPLES))


def select_experts(scores: dict[str, float], none_threshold: float | None = None, second_threshold: float | None = None) -> list[str]:
    """Sparse activation. Top-1 if it clears `none_threshold` (else nothing). Synthesis only when it is the top expert
    (it then pulls in sdk and live itself). Otherwise add the other of sdk/live as the runner-up if it clears `second_threshold`."""
    none_threshold = settings.gate_none_threshold if none_threshold is None else none_threshold
    second_threshold = settings.gate_second_threshold if second_threshold is None else second_threshold
    ranked = sorted(EXPERTS, key=lambda e: (-scores.get(e, 0.0), EXPERTS.index(e)))
    top = ranked[0]
    if scores.get(top, 0.0) < none_threshold:
        return []
    if top == "synthesis":
        return ["synthesis"]
    other = next(e for e in ranked[1:] if e != "synthesis")
    return [top, other] if scores.get(other, 0.0) >= second_threshold else [top]


def executed_for(selected: list[str]) -> list[str]:
    """Synthesis consumes the other two experts' outputs, so selecting it also runs them."""
    return ["sdk", "live", "synthesis"] if "synthesis" in selected else list(selected)


class HeuristicGate:
    router = AzureRouter()

    def score(self, query: str) -> dict[str, float]:
        from ..models import Route
        route = self.router.decide(query).route
        comparison = bool(COMPARE.search(query))
        if route == Route.NONE:
            return {"sdk": 0.0, "live": 0.0, "synthesis": 0.0}
        if route == Route.RAG:
            return {"sdk": .85, "live": .15, "synthesis": .05}
        if route == Route.MCP:
            return {"sdk": .15, "live": .85, "synthesis": .05}
        return {"sdk": .5, "live": .5, "synthesis": .85} if comparison else {"sdk": .75, "live": .7, "synthesis": .2}


class Gate:
    """Preference order: fine-tuned scorer -> prompted LLM -> heuristic. Each failure falls through to the next with a warning.
    `scorer` is anything with a synchronous `score(query) -> {expert: probability}` (see finetuned_gate.FineTunedScorer)."""

    def __init__(self, llm: LLM | None = None, *, use_llm: bool = True, timeout: float | None = None, scorer=None):
        self.llm, self.use_llm = llm, use_llm and llm is not None
        self.scorer = scorer
        self.timeout = timeout or settings.gate_timeout_s
        self.heuristic = HeuristicGate()

    @classmethod
    def from_settings(cls, llm: LLM | None, backend: str | None = None) -> "Gate":
        backend = backend or settings.gate_backend
        scorer = None
        if backend in ("auto", "finetuned"):
            from .finetuned_gate import FineTunedScorer
            if FineTunedScorer.available(settings.gate_adapter_path):
                scorer = FineTunedScorer(settings.gate_adapter_path)
        use_llm = settings.agents_use_llm and backend in ("auto", "finetuned", "llm")
        return cls(llm, use_llm=use_llm, scorer=scorer)

    async def llm_scores(self, query: str) -> tuple[dict[str, float], Usage]:
        res = await self.llm.chat([{"role": "system", "content": GATE_SYSTEM}, {"role": "user", "content": f"Message: {query}"}],
                                  schema=GATE_SCHEMA, timeout=self.timeout)
        try:
            raw = json.loads(res.content)
            scores = {e: max(0.0, min(1.0, float(raw[e]))) for e in EXPERTS}
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMUnavailable(f"unparseable gate output: {res.content[:80]!r}") from exc
        return scores, Usage(llm_calls=1, prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens)

    async def decide(self, query: str) -> GateDecision:
        started = time.perf_counter()
        warnings, usage, method = [], Usage(), "heuristic"
        scores = None
        if self.scorer is not None:
            try:
                scores = await asyncio.to_thread(self.scorer.score, query)
                method = "finetuned"
            except Exception as exc:  # missing weights, CUDA out of memory, ...: fall through, never fail the request
                warnings.append(f"fine-tuned gate unavailable ({type(exc).__name__}); trying the next gate")
        if scores is None and self.use_llm:
            try:
                scores, usage = await self.llm_scores(query)
                method = "llm"
            except LLMUnavailable as exc:
                warnings.append(f"LLM gate unavailable ({exc}); used the heuristic gate")
        if scores is None:
            scores = self.heuristic.score(query)
        selected = select_experts(scores)
        return GateDecision(scores={k: round(v, 3) for k, v in scores.items()}, selected=selected, executed=executed_for(selected),
                            method=method, latency_ms=round((time.perf_counter() - started) * 1000, 1), usage=usage, warnings=warnings)
