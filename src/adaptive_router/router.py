"""The smart router: given what the NLP layer understood, decide WHICH CLOUDS to consult and whether the SDK expert applies.

It works from three things and always says why:
  1. evidence in the wording: a cloud named ("AWS"), a service only one cloud has ("S3", "BigQuery"), a code identifier ("boto3");
  2. what the question asks for: one cloud, a comparison between named clouds, or "which cloud / what is the AWS equivalent of..." (all of them);
  3. the live state of each documentation source: unconfigured sources (for example the official Google server without a key) and sources whose circuit breaker is
     open are skipped, healthy ones are ordered fastest first.
The user can override all of it by choosing clouds in the UI ("chosen").

Modes:  single   one cloud was clearly meant
        compare  two or more clouds were named: each is consulted and the answer compares them
        all      no cloud named (or a cross-cloud question): every available cloud is consulted
        chosen   the user picked the clouds
It never raises (the orchestrator also guards it) and makes no model call: it adds microseconds."""
from dataclasses import asdict, dataclass, field

from .config import settings
from .providers import PROVIDERS

ROUTER_VERSION = "router-2"  # part of the answer-cache identity


@dataclass
class ProviderPlan:
    id: str
    name: str
    short: str
    source: str  # citation source label of its documentation
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    available: bool = True
    searched: bool = True  # will the live-docs expert look here
    note: str = ""  # why it is not available, when it is not
    avg_ms: int | None = None  # smoothed documentation latency seen so far


@dataclass
class CloudRoute:
    mode: str
    providers: list[ProviderPlan]
    sdk_applicable: bool  # the installed-SDK index exists only for Azure
    summary: str
    warnings: list[str] = field(default_factory=list)  # reserved: problems the router itself found
    notes: list[str] = field(default_factory=list)  # informational: clouds skipped in "all" mode and why

    @property
    def search_ids(self) -> list[str]:
        return [p.id for p in self.providers if p.searched]

    def as_dict(self) -> dict:
        d = asdict(self)
        d["search"] = self.search_ids
        return d


class CloudRouter:
    def __init__(self, hub=None, max_providers: int | None = None):
        self.hub = hub  # DocsHub or None (tests / no health information: every cloud counts as available)
        self.max_providers = max_providers or settings.router_max_providers

    def identity(self) -> str:
        return ROUTER_VERSION + ":" + (self.hub.identity() if self.hub else "nohub")

    # ----------------------------------------------------------------------------------------------------------------------------
    def route(self, u, forced: list[str] | None = None) -> CloudRoute:
        evidence = getattr(u, "provider_evidence", {}) or {}
        strong = list(getattr(u, "providers", []) or [])
        forced = [p for p in dict.fromkeys(forced or []) if p in PROVIDERS][: self.max_providers]
        cross = bool(getattr(u, "cross_cloud", False))
        if forced:
            mode, ids = "chosen", forced
        elif cross or not strong:
            mode = "all"
            ids = strong + [p for p in PROVIDERS if p not in strong]  # clouds the wording points at first
        elif len(strong) == 1:
            mode, ids = "single", strong
        else:
            mode, ids = "compare", strong[: self.max_providers]
        plans = [self._plan(pid, mode, evidence.get(pid)) for pid in ids]
        if mode == "all":  # nothing was named, so order by who has been answering fastest (named clouds stay first)
            plans.sort(key=lambda p: (-p.score, p.avg_ms if p.avg_ms is not None else 10**9))
            plans = plans[: self.max_providers]
        warnings, notes = [], []
        if mode == "all":  # nothing was named: skip clouds that cannot answer right now, and say so
            for p in plans:
                if not p.available:
                    notes.append(p.note if p.note.lower().startswith(p.short.lower()) else f"{p.short}: {p.note}")
                    p.searched = False
            if not any(p.searched for p in plans):
                for p in plans:  # nothing healthy to prefer: try them anyway so the failure is reported, not silent
                    p.searched = True
                notes = []
        # An explicitly named or chosen cloud is never silently dropped or swapped for another: the docs expert tries it and reports
        # the real reason (for example a missing API key) as a warning on the answer.
        azure_only = [p.id for p in plans] == ["azure"]
        no_cloud_but_code = mode == "all" and bool(getattr(u, "symbols", [])) and not cross
        return CloudRoute(mode=mode, providers=plans, sdk_applicable=azure_only or no_cloud_but_code,
                          summary=self._summary(mode, plans), warnings=warnings, notes=notes)

    def _plan(self, pid: str, mode: str, ev: dict | None) -> ProviderPlan:
        p = PROVIDERS[pid]
        plan = ProviderPlan(pid, p.name, p.short, p.docs_source, score=float((ev or {}).get("score", 0)),
                            reasons=list((ev or {}).get("reasons", [])))
        if mode == "chosen":
            plan.reasons = ["you selected it"] + plan.reasons
        elif mode == "all" and not plan.reasons:
            plan.reasons = ["no cloud was named, so every cloud is consulted"]
        if self.hub is not None:
            plan.available = self.hub.available(pid)
            plan.note = "" if plan.available else self.hub.why_unavailable(pid)
            h = self.hub.health.get(pid)
            plan.avg_ms = None if h is None or h.ewma_ms is None else round(h.ewma_ms)
        return plan

    @staticmethod
    def _summary(mode: str, plans: list[ProviderPlan]) -> str:
        names = [p.short for p in plans if p.searched] or [p.short for p in plans]
        joined = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
        return {"single": f"One cloud: {joined}", "compare": f"Comparing {joined}", "chosen": f"You chose {joined}",
                "all": f"No cloud named: consulting {joined}"}.get(mode, joined)
