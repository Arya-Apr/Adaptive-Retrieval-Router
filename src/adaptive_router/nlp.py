"""Query understanding: a deterministic NLP layer that runs before routing.

It turns a raw question into a structured `Understanding`: cleaned text, repaired typos, an intent (what the user is trying to do),
the cloud providers, services and code symbols mentioned, and a focused retrieval query with conversational filler removed. It makes no model
call and never raises, so it adds microseconds and cannot be a new way for a request to fail.

It is used three ways (see agents/orchestrator.py and agents/experts.py):
  * routing safety net: a real question can never fall through the gate to the small-talk reply, and a "where do I start" question
    always reaches the live-docs expert (`adjust_gate`);
  * retrieval focus: the live expert searches for the rewritten query, not the user's chatter;
  * source ranking: for learning questions, overview / get-started / training pages outrank forum threads (`rank_learn_results`).
"""
import difflib
import re
from dataclasses import asdict, dataclass, field

from .providers import CROSS_CLOUD, PROVIDERS, PROVIDERS_VERSION, SERVICES, detect, find_services

NLP_VERSION = f"nlp-2+{PROVIDERS_VERSION}"  # bump when rules change: it is part of the answer-cache identity
INTENTS = ("chitchat", "learn", "compare", "troubleshoot", "latest", "howto", "reference", "lookup")

# Words people mistype that matter for retrieval. Tokens are only ever corrected TO one of these, never to arbitrary words.
VOCAB = ("azure", "storage", "blob", "container", "credential", "identity", "authentication", "authorization", "kubernetes", "openai",
         "cognitive", "functions", "function", "machine", "learning", "foundry", "search", "vault", "cosmos", "monitor", "pipeline",
         "deployment", "documentation", "tutorial", "overview", "quickstart", "beginner", "upload", "download", "managed", "service",
         "amazon", "google", "bucket", "lambda", "dynamodb", "bigquery", "instance", "database", "serverless", "compute")

# Real service words are never "repaired": "Secrets Manager" must not become "Secrets Managed" (one letter apart from "managed").
PROTECTED = {w.lower() for _, name, _ in SERVICES for w in re.findall(r"[A-Za-z]{4,}", name)} | {"manager", "managers", "engine", "buckets", "databases", "instances", "services"}

FILLER = [
    r"^(?:hi|hello|hey)[,!. ]+", r"\b(?:please|kindly|thanks|thank you)\b", r"\b(?:can|could|would) you (?:please )?(?:tell|show|help|explain)(?: me)?\b",
    r"\bi (?:want|would like|need|wish|am trying|'d like) to\b", r"\bi(?:'m| am) (?:looking|trying|wanting) to\b", r"\btell me (?:about|how)\b",
    r"\bwhich (?:document|doc|docs|page|article|tutorial|guide|resource)s?(?: (?:should|do|can|would) i)?(?: (?:refer|read|look|start|begin|use|go))?(?: (?:to|at|with|from))?(?: first)?\b",
    r"\bwhat (?:should|do) i (?:read|refer to|look at|start with)(?: first)?\b", r"\b(?:should|do) i (?:refer|read|start)(?: to| with)?(?: first)?\b",
    r"\bany (?:good )?(?:docs?|documents?|resources?|tutorials?)\b", r"\bfor (?:a )?beginners?\b",
]

_CHAT_PHRASE = (r"(?:hi+|hello|hey+|yo|good (?:morning|afternoon|evening)|thanks?(?: you)?|thank you|bye|goodbye|ok(?:ay)?|cool|nice|"
                r"how are you|how(?:'s| is) it going|how(?:'s| is) everything|what'?s up|who are you|what can you do|help)(?: there| atlas| everyone| again)?")
_CHITCHAT = re.compile(rf"^\W*(?:{_CHAT_PHRASE}\W+)*{_CHAT_PHRASE}\W*$", re.I)  # one or more phrases: "hey, how is it going?"
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("compare", re.compile(r"\b(?:compare|comparison|versus|vs\.?|differences?|differs?|different from|better than|or should i use)\b", re.I)),
    ("troubleshoot", re.compile(r"\b(?:errors?|exceptions?|fails?|failed|failing|failure|not working|broken|raises?|raised|throws?|cannot|can'?t|unable|"
                                r"why (?:does|is|do|am)|404|403|401|500|denied|timeout|timed out|doesn'?t work)\b", re.I)),
    ("learn", re.compile(r"\b(?:learn(?:ing)?|get(?:ting)? started|where (?:do|should|to) i? ?(?:start|begin)|start(?:ing)? with|begin(?:ner)?s?|introduction|intro to|"
                         r"tutorials?|learning path|training (?:path|module)s?|(?:which|what) (?:document|doc|docs|page|article|guide|resource)s?|refer (?:to )?first|read first|"
                         r"new to|overview|primer|basics?|crash course|roadmap)\b", re.I)),
    ("latest", re.compile(r"\b(?:latest|current(?:ly)?|newest|recent(?:ly)?|new features?|pricing|price|cost|costs|deprecat\w*|retir\w*|"
                          r"release notes?|what'?s new|preview|generally available|202\d)\b", re.I)),
    ("howto", re.compile(r"\b(?:how (?:do|can|to|would|should)|steps? to|ways? to|example of|sample|snippet|show me how)\b", re.I)),
    ("reference", re.compile(r"\b(?:signature|parameters?|arguments?|returns?|attributes?|methods?|class(?:es)?|function|property|properties|"
                             r"what does .* (?:do|return)|accepts?)\b", re.I)),
]
_SYMBOL = re.compile(r"\b(?:[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+|[a-z]+(?:_[a-z0-9]+)+|[A-Za-z]+\.[A-Za-z_]+(?:\.[A-Za-z_]+)*\(?\)?)\b")
_LEARN_BOOST = [(re.compile(p), w) for p, w in [
    (r"/training/", 3.0), (r"/get-started|/getting-started|/quickstart", 2.6), (r"/what-is|/overview|/introduction|/concepts", 2.4),
    (r"/azure/", 0.8), (r"/(?:answers|q-a)/", -3.0), (r"/samples?/|/previous-versions/", -1.0),
    (r"/welcome|/userguide/|/docs/overview|/docs/quickstart", 1.2), (r"/blogs?/", -1.5), (r"repost\.aws|stackoverflow\.com", -3.0)]]
_LEARN_TITLE = re.compile(r"\b(?:overview|introduction|get started|getting started|what is|learning path|quickstart|fundamentals|concepts)\b", re.I)


@dataclass
class Understanding:
    original: str
    cleaned: str
    intent: str
    confidence: float  # how many independent signals agreed; a heuristic, not a probability
    topics: list[str] = field(default_factory=list)  # canonical service / concept names (any cloud)
    symbols: list[str] = field(default_factory=list)  # code identifiers mentioned (CamelCase, snake_case, dotted)
    search_query: str = ""  # the focused query retrieval should use
    corrections: list[dict] = field(default_factory=list)  # [{"from": "stoarge", "to": "storage"}]
    answer_hint: str = ""  # one instruction for the answering expert
    providers: list[str] = field(default_factory=list)  # clouds the wording points at, strongest first (router.py makes the final choice)
    provider_evidence: dict = field(default_factory=dict)  # {provider: {"score", "reasons"}}
    cross_cloud: bool = False  # asks about equivalents / alternatives / "which cloud": consult every provider
    route: dict | None = None  # the smart router's decision (router.py), attached by the orchestrator

    def as_dict(self) -> dict:
        return asdict(self)


def clean(text: str) -> str:
    text = re.sub(r"[​-‍﻿]", "", text or "")  # zero-width characters from copy-paste
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"([?!.,])\1{1,}", r"\1", text)  # "???" -> "?"
    return text


def correct_typos(text: str) -> tuple[str, list[dict]]:
    """Fix near-misses of cloud vocabulary ("stoarge" -> "storage"). Conservative: len >= 5, similarity >= 0.84, vocabulary words only."""
    fixes, out = [], []
    for token in re.split(r"(\W+)", text):
        low = token.lower()
        if len(low) >= 5 and low.isalpha() and low not in VOCAB and low not in PROTECTED and low.removesuffix("s") not in VOCAB:  # a plural is not a typo
            match = difflib.get_close_matches(low, VOCAB, n=1, cutoff=0.84)
            if match and abs(len(match[0]) - len(low)) <= 2:
                fixes.append({"from": token, "to": match[0]})
                token = match[0].capitalize() if token[:1].isupper() else match[0]
        out.append(token)
    return "".join(out), fixes


def _topics(text: str) -> list[str]:
    return [name for name, _ in find_services(text)]  # a specific service consumes its words, so "Azure AI Search" is not also "Azure AI"


def _strip_filler(text: str) -> str:
    out = text
    for pattern in FILLER:
        out = re.sub(pattern, " ", out, flags=re.I)
    out = re.sub(r"\s+", " ", out).strip(" ,.;:?!-")
    out = re.sub(r"^(?:about|on|of|with|to|for|the|a|an|and)\s+", "", out, flags=re.I)
    return out.strip(" ,.;:?!-")


def understand(query: str) -> Understanding:
    """Never raises. Worst case it returns the cleaned query with intent `lookup`."""
    try:
        return _understand(query)
    except Exception:  # a bug here must degrade to "no extra understanding", not break the request
        q = clean(query if isinstance(query, str) else "")
        return Understanding(original=str(query), cleaned=q, intent="lookup", confidence=0.0, search_query=q)


def _understand(query: str) -> Understanding:
    cleaned = clean(query)
    fixed, corrections = correct_typos(cleaned)
    if _CHITCHAT.match(fixed):
        return Understanding(original=query, cleaned=cleaned, intent="chitchat", confidence=1.0, search_query=fixed, corrections=corrections)
    symbols = list(dict.fromkeys(m.group(0).rstrip("()") for m in _SYMBOL.finditer(fixed)))
    topics = _topics(fixed)
    evidence = detect(fixed)
    providers = [pid for pid, e in sorted(evidence.items(), key=lambda kv: -kv[1]["score"]) if e["score"] >= 2]
    hits = [name for name, pattern in _PATTERNS if pattern.search(fixed)]
    # A comparison needs two things being compared; "vs"/"difference" alone with one topic is still a comparison of it with the docs.
    intent = hits[0] if hits else ("reference" if symbols else "lookup")
    if "learn" in hits and "compare" not in hits and symbols and not topics:
        intent = "reference"
    confidence = round(min(1.0, 0.45 + 0.2 * len(hits) + 0.15 * bool(topics) + 0.1 * bool(symbols)), 2) if hits or symbols else 0.3
    stripped = _strip_filler(fixed)
    if intent == "learn" and topics:
        search = f"{topics[0]} documentation overview get started"
        hint = ("The user wants a starting point. Name ONE document to read first (its title and [n]), say in one sentence why it is the right "
                "start, then list at most two documents to read next. Prefer official overview, get-started or learning-path pages over "
                "forum or Q&A threads.")
    elif intent == "learn":
        search = f"{stripped or fixed} overview get started"
        hint = "The user wants a starting point. Name one document to read first and why, then at most two to read next. Prefer official overview pages."
    elif intent == "troubleshoot":
        search, hint = stripped or fixed, "The user hit a problem. Give the most likely cause and the fix first; cite the page that says so."
    elif intent == "latest":
        search, hint = stripped or fixed, "The user wants current information. State what is current and mention anything the page says is deprecated or in preview."
    else:
        search, hint = stripped or fixed, ""
    if len(search) < 3:
        search = fixed
    return Understanding(original=query, cleaned=cleaned, intent=intent, confidence=confidence, topics=topics, symbols=symbols,
                         search_query=search, corrections=corrections, answer_hint=hint, providers=providers, provider_evidence=evidence,
                         cross_cloud=bool(CROSS_CLOUD.search(fixed)))


def adjust_gate(scores_selected: list[str], executed: list[str], u: Understanding) -> tuple[list[str], str]:
    """Routing safety net. Returns (selected experts, note). The note is empty when the gate's choice is kept.
    Rules, in order: small talk is left to the gate; a real question may never end up with no expert; a question about a cloud with no SDK
    index (AWS, Google Cloud, or several clouds at once) goes to live docs only; a learning question must reach
    the live-docs expert; a question that names a code symbol and nothing else must reach the SDK expert."""
    selected = list(scores_selected)
    if u.intent == "chitchat":
        return selected, ""
    sdk_ok = (u.route or {}).get("sdk_applicable", True)  # the installed-SDK index only covers Azure
    if not executed:  # the gate called a real question small talk
        pick = "sdk" if sdk_ok and u.intent == "reference" and u.symbols and not u.topics else "live"
        return [pick], f"gate selected no expert for a {u.intent} question; routed to {pick}"
    if not sdk_ok and selected != ["live"]:
        return ["live"], "the SDK reference index only covers Azure packages, so this question is answered from the providers' live documentation"
    if u.intent == "learn" and "live" not in selected and "synthesis" not in selected:
        return (selected + ["live"])[:2], "learning question: added the live-docs expert"
    return selected, ""


def rank_learn_results(hits: list, intent: str) -> list:
    """For learning questions, rank official overview / get-started / training pages above forum threads. Stable for other intents."""
    if intent != "learn":
        return list(hits)

    def weight(h) -> float:
        url = getattr(h, "url", "") or ""
        w = sum(weight for pattern, weight in _LEARN_BOOST if pattern.search(url))
        return w + (1.5 if _LEARN_TITLE.search(getattr(h, "title", "") or "") else 0)
    return [h for _, h in sorted(enumerate(hits), key=lambda ih: (-weight(ih[1]), ih[0]))]


# The orchestrator sets this for the duration of a request; experts read it. A ContextVar is inherited by asyncio tasks (gather,
# wait_for), so no expert signature has to change and an expert run outside the orchestrator (tests, scripts) simply sees None.
from contextvars import ContextVar

_focus: ContextVar["Understanding | None"] = ContextVar("atlas_focus", default=None)


def set_focus(u: "Understanding | None"):
    return _focus.set(u)


def reset_focus(token) -> None:
    _focus.reset(token)


def current_focus() -> "Understanding | None":
    return _focus.get()
