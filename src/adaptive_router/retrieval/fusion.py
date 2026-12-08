"""Reciprocal rank fusion (Cormack et al., 2009)."""
from collections import defaultdict


def rrf(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Fuse ranked id lists. score(d) = sum over lists of 1 / (k + rank), rank starting at 1.

    Only ranks matter, so BM25 scores (unbounded) and cosine similarities (0..1) need no calibration.
    Ties break by the first list that contained the id, then by id, so output is deterministic.
    """
    score: dict[str, float] = defaultdict(float)
    first_seen: dict[str, tuple[int, int]] = {}
    for li, ranking in enumerate(rankings):
        for rank, doc_id in enumerate(ranking, 1):
            score[doc_id] += 1.0 / (k + rank)
            first_seen.setdefault(doc_id, (li, rank))
    return sorted(score.items(), key=lambda kv: (-kv[1], first_seen[kv[0]], kv[0]))
