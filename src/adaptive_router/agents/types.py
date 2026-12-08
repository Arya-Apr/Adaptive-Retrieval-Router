from typing import Literal

from pydantic import BaseModel, Field

EXPERTS = ("sdk", "live", "synthesis")
Status = Literal["ok", "degraded", "timeout", "error"]


class Citation(BaseModel):
    id: int  # 1-based; numbering is local to the producer until the judge renumbers globally
    title: str
    url: str
    source: Literal["azure-sdk", "microsoft-learn", "aws-docs", "google-cloud-docs"]
    expert: str
    snippet: str = ""
    score: float | None = None  # relevance signal from the producer (sigmoid of cross-encoder logit for SDK hits)


class Step(BaseModel):
    kind: Literal["llm", "tool"]
    name: str
    detail: str = ""
    ms: float = 0.0


class Usage(BaseModel):
    llm_calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    def add(self, other: "Usage") -> None:
        self.llm_calls += other.llm_calls
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens


class ExpertOutput(BaseModel):
    expert: str
    status: Status
    mode: Literal["llm", "deterministic"] = "llm"
    answer: str = ""
    confidence: float = Field(0.0, ge=0, le=1)
    citations: list[Citation] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    latency_ms: float = 0.0
    warnings: list[str] = Field(default_factory=list)

    @property
    def usable(self) -> bool:
        return self.status in ("ok", "degraded") and bool(self.answer.strip())


class GateDecision(BaseModel):
    scores: dict[str, float]
    selected: list[str]  # experts the gate chose (at most two)
    executed: list[str]  # selected plus the upstream experts a selected synthesis expert needs
    method: Literal["finetuned", "llm", "heuristic"]
    latency_ms: float = 0.0
    usage: Usage = Field(default_factory=Usage)
    warnings: list[str] = Field(default_factory=list)
    cached: bool = False
    adjusted: str = ""  # set when the NLP safety net changed the gate's choice


class AskRequest(BaseModel):
    query: str = Field(min_length=2, max_length=2000)
    user_id: str = Field(min_length=1)
    providers: list[Literal["azure", "aws", "gcp"]] | None = Field(default=None, max_length=3)  # optional: consult exactly these clouds


class AskResponse(BaseModel):
    request_id: str
    query: str
    gate: GateDecision
    experts: list[ExpertOutput]
    answer: str
    confidence: float = Field(ge=0, le=1)
    citations: list[Citation]
    warnings: list[str] = Field(default_factory=list)
    degraded: bool = False
    latency_ms: float = 0.0
    understanding: dict | None = None  # nlp.Understanding.as_dict(): intent, topics, rewritten search query, typo fixes
    served_from_cache: bool = False
    cache_age_s: float = 0.0
    timings_ms: dict[str, float] = Field(default_factory=dict)  # wall time per stage: gate, experts, synthesis, judge
