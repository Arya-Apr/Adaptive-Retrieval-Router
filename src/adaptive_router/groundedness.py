"""Is each claim in an answer actually supported by the source it cites?

The check is deterministic: no model judges another model, so the same answer always gets the same verdict and the rule can be read in a
minute. For every sentence that carries a citation marker like [2] it looks at the text of the cited source(s) and requires:

  * every **code name** the sentence puts in backticks (a method, class or attribute: `send_messages`, `ServiceBusClient`) to appear in
    the source (compared ignoring case, and ignoring underscores, so `send_message` matches the SendMessage action);
  * every **number** in the sentence to appear in the source (an invented limit or version is the classic hallucination);
  * enough of its other **content words** to appear (at least 55 percent, after a light stem).

What it does and does not prove. It catches invented names, invented numbers and sentences about something the page never mentions. It
does NOT prove a sentence is true: a sentence that reuses the page's words but reverses their meaning passes, and a correct paraphrase
that shares few words with the page can fail. Treat the rates as a floor for "has a source behind it", not as a measure of truth.
A sentence whose source text is not available is reported as `unverifiable` and left out of the rate, never counted as supported.
"""
import re
from dataclasses import dataclass, field

REF = re.compile(r"\[(\d+)\]")
COVERAGE_MIN = 0.55
MIN_WORDS_FOR_COVERAGE = 3
STOP = set("""about above after again also always and any are because been before being below between both but can cannot could does doing done down during each
either else even every from further gets give given gives has have having here how however into its itself just keep like made make many may might more most much must
need needs never none nor not only onto other otherwise our out over own page pages per same should since some such than that the their them then there these they this
those through thus too under until upon use used uses using very was were what when where whether which while who whom why will with within without would you your""".split())
HEDGE = re.compile(r"\b(do(?:es)? not|doesn't|don't|did not|could not|couldn't|cannot|can't|unable|nothing (?:about|on)|no (?:page|source|result|information)|"
                   r"not (?:answer|cover|mention|say|find|found|available))\b", re.I)


def stem(w: str) -> str:
    if len(w) > 5 and w.endswith("ies"):
        w = w[:-3] + "y"
    elif w.endswith(("sses", "shes", "ches", "xes", "zes")):
        w = w[:-2]
    elif len(w) > 6 and w.endswith("ing"):
        w = w[:-3]
    elif len(w) > 5 and w.endswith("ed"):
        w = w[:-2]
    elif len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is")):
        w = w[:-1]
    return w[:-1] if len(w) > 4 and w.endswith("e") else w


def words(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z][a-z0-9]{3,}", text.lower()) if w not in STOP}


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])", text)}


def sentences(text: str) -> list[str]:
    out = []
    for block in re.split(r"\n+", text):
        block = block.strip().lstrip("-*• ").strip()
        if block:
            out += [p.strip() for p in re.split(r"(?<=[.!?])(?:\s*\[\d+\])*\s+(?=[A-Z`\[(])", block) if p.strip()]
    return out


def code_names(sentence: str) -> list[str]:
    """Names a sentence asserts exist: called functions, dotted attributes, and bare single names in backticks. Variables the answer invents
    for an example (`sender` in `sender.send_messages(message)`) are not asserted to exist in the docs, so they are not required."""
    found: list[str] = []
    for span in re.findall(r"`([^`\n]+)`", sentence):
        if re.fullmatch(r"[A-Za-z_][\w]*(?:\(\))?", span):
            found.append(span.removesuffix("()"))
            continue
        found += re.findall(r"([A-Za-z_]\w*)\(", span)  # called: send_messages(
        found += re.findall(r"\.([A-Za-z_]\w*)", span)  # attribute after a dot
    out: list[str] = []
    for n in found:
        if len(n) >= 3 and n.lower() not in {x.lower() for x in out}:
            out.append(n)
    return out


def _has_name(name: str, pool: str, squashed: str) -> bool:
    if re.search(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])", pool, re.I):
        return True
    sq = re.sub(r"[^a-z0-9]", "", name.lower())
    return len(sq) >= 6 and sq in squashed  # send_message ~ SendMessage


@dataclass
class ClaimResult:
    text: str
    refs: tuple[int, ...]
    status: str  # supported | unsupported | unverifiable | vacuous | dangling
    coverage: float = 1.0
    missing_code: list[str] = field(default_factory=list)
    missing_numbers: list[str] = field(default_factory=list)
    reason: str = ""


@dataclass
class Report:
    claims: list[ClaimResult]
    uncited: list[str]  # factual sentences with no citation at all
    unused_citations: list[int]

    def count(self, status: str) -> int:
        return sum(1 for c in self.claims if c.status == status)

    @property
    def checked(self) -> int:
        return self.count("supported") + self.count("unsupported") + self.count("dangling")

    @property
    def supported_rate(self) -> float | None:
        return None if self.checked == 0 else self.count("supported") / self.checked

    @property
    def fully_supported(self) -> bool | None:
        return None if self.checked == 0 else self.count("unsupported") + self.count("dangling") == 0

    def as_dict(self) -> dict:
        return {"claims": len(self.claims), "supported": self.count("supported"), "unsupported": self.count("unsupported"),
                "dangling": self.count("dangling"), "unverifiable": self.count("unverifiable"), "vacuous": self.count("vacuous"),
                "supported_rate": self.supported_rate, "fully_supported": self.fully_supported, "uncited_sentences": len(self.uncited),
                "unsupported_claims": [{"text": c.text, "refs": list(c.refs), "reason": c.reason} for c in self.claims if c.status in ("unsupported", "dangling")]}


def check_claim(sentence: str, sources: dict[int, str]) -> ClaimResult:
    refs = tuple(sorted({int(n) for n in REF.findall(sentence)}))
    body = REF.sub(" ", sentence)
    missing_refs = [r for r in refs if r not in sources]
    if missing_refs:
        return ClaimResult(sentence, refs, "dangling", 0.0, reason=f"cites [{missing_refs[0]}], which is not a source of this answer")
    texts = [sources[r] for r in refs]
    if not any(t.strip() for t in texts):
        return ClaimResult(sentence, refs, "unverifiable", 0.0, reason="the text of the cited source was not available")
    pool = "\n".join(texts)
    squashed = re.sub(r"[^a-z0-9]", "", pool.lower())
    prose = re.sub(r"`[^`\n]*`", " ", body)
    names = code_names(body)
    miss_code = [n for n in names if not _has_name(n, pool, squashed)]
    nums = numbers(prose)
    miss_nums = sorted(n for n in nums if n not in numbers(pool))
    w = words(prose)
    coverage = 1.0 if not w else len(w & words(pool)) / len(w)
    reasons = []
    if miss_code:
        reasons.append("not in the cited source: " + ", ".join(f"`{n}`" for n in miss_code))
    if miss_nums:
        reasons.append("number not in the cited source: " + ", ".join(miss_nums))
    if len(w) >= MIN_WORDS_FOR_COVERAGE and coverage < COVERAGE_MIN:
        reasons.append(f"only {coverage:.0%} of its content words appear in the cited source")
    if reasons:
        return ClaimResult(sentence, refs, "unsupported", coverage, miss_code, miss_nums, "; ".join(reasons))
    if not names and not nums and len(w) < MIN_WORDS_FOR_COVERAGE:
        return ClaimResult(sentence, refs, "vacuous", coverage, reason="too little content to check")
    return ClaimResult(sentence, refs, "supported", coverage)


def check_answer(answer: str, sources: dict[int, str]) -> Report:
    """`sources` maps the citation numbers used in `answer` to the text of the cited page (or snippet)."""
    claims, uncited = [], []
    for s in sentences(answer):
        if REF.search(s):
            claims.append(check_claim(s, sources))
        elif len(s.split()) >= 6 and not s.rstrip().endswith("?") and not HEDGE.search(s):
            uncited.append(s)
    used = {r for c in claims for r in c.refs}
    return Report(claims, uncited, sorted(set(sources) - used))


_DECLINE = re.compile(r"\b(could not|couldn't|cannot|can't|unable to|did not|didn't) (find|locate|determine|answer)\b|"
                      r"\bnot (?:mentioned|documented|covered|found|available|a (?:real|valid|known))\b|\bno (?:information|documentation|mention|such|results?)\b|"
                      r"\bnone of the\b|\bdoes(?:n't| not) (?:exist|answer|mention|provide|contain|include|cover|say|describe|address)\b|\bi (?:do not|don't) know\b", re.I)


def abstains(answer: str) -> bool:
    """Does the answer as a whole decline ("I could not find...", "not mentioned in the documentation") instead of answering?
    A passing remark ("the page does not name it explicitly") inside a real answer is not a refusal: it takes the first sentence declining,
    or at least half of the sentences."""
    parts = [x for x in sentences(answer) if x]
    if not parts:
        return False
    declining = [bool(_DECLINE.search(x)) for x in parts]
    return declining[0] or sum(declining) / len(parts) >= 0.5
