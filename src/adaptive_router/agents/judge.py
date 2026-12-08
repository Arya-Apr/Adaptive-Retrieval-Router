"""Aggregates expert outputs into one answer with per-source citations. Deterministic: no model call."""
import re
from dataclasses import dataclass, field

from .types import Citation, ExpertOutput

REF = re.compile(r"\[(\d+)\]")
LABEL = {"sdk": "Installed SDK", "live": "Current docs", "synthesis": "Comparison"}
LOW_CONFIDENCE = 0.35


@dataclass
class Judged:
    answer: str = ""
    confidence: float = 0.0
    citations: list[Citation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _renumber(out: ExpertOutput, registry: dict[str, Citation]) -> tuple[str, list[Citation]]:
    """Give the expert's local [n] markers global numbers (one per distinct URL) and return its rewritten answer."""
    mapping: dict[int, int] = {}
    for c in out.citations:
        g = registry.get(c.url)
        if g is None:
            g = c.model_copy(update={"id": len(registry) + 1})
            registry[c.url] = g
        mapping[c.id] = g.id
    text = REF.sub(lambda m: f"[{mapping[int(m.group(1))]}]" if int(m.group(1)) in mapping else "", out.answer)
    return text, [registry[c.url] for c in out.citations]


def judge(outputs: list[ExpertOutput], activated: list[str]) -> Judged:
    """`activated`: the experts the gate selected/executed. Every failure becomes a warning, never an exception."""
    by = {o.expert: o for o in outputs}
    result = Judged()
    for o in outputs:
        result.warnings += o.warnings
        if o.status in ("timeout", "error") and not o.warnings:
            result.warnings.append(f"{LABEL.get(o.expert, o.expert)} expert {o.status}")
    usable = {k: o for k, o in by.items() if o.usable}
    synth = usable.get("synthesis")
    firsts = [usable[k] for k in ("sdk", "live") if k in usable]
    # A comparison is only trusted if the synthesis expert is itself confident, or has nothing better to defer to.
    if synth and (synth.confidence >= LOW_CONFIDENCE or not firsts):
        chosen = [synth]
    else:
        chosen = firsts
        if synth:
            result.warnings.append("Comparison was low confidence; showing each source separately")
    if not chosen:
        result.warnings.append("No expert produced a usable answer")
        return result
    registry: dict[str, Citation] = {}
    sections = []
    for o in chosen:
        text, _ = _renumber(o, registry)
        low = o.confidence < LOW_CONFIDENCE
        sections.append((f"{LABEL[o.expert]}" + (" (low confidence)" if low else "") + ": " if len(chosen) > 1 else ("(low confidence) " if low else "")) + text)
        if low:
            result.warnings.append(f"{LABEL[o.expert]} answer is low confidence ({o.confidence:.2f})")
    result.answer = "\n\n".join(sections)
    # Confidence: mean of the experts whose answers are shown, discounted by the share of activated experts that failed.
    wanted = [e for e in activated if e != "synthesis"] if chosen[0].expert != "synthesis" else ["synthesis"]
    delivered = sum(1 for o in chosen)
    result.confidence = round(sum(o.confidence for o in chosen) / len(chosen) * min(1.0, delivered / max(len(wanted), 1)), 3)
    result.citations = sorted(registry.values(), key=lambda c: c.id)
    return result
