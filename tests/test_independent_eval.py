"""The independent evaluation's own arithmetic and file checks (the end-to-end run needs a live model and is not part of pytest)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("independent_run", ROOT / "evaluation" / "independent" / "run.py")
run = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run)


def test_wilson_interval_behaves():
    assert run.wilson(0, 0) == (0.0, 0.0)
    lo, hi = run.wilson(36, 36)
    assert 0.9 < lo < 1.0 and hi == 1.0 or hi > 0.999
    lo, hi = run.wilson(1, 3)
    assert 0.05 < lo < 0.1 and 0.7 < hi < 0.85  # a third of three is nowhere near certain
    lo, hi = run.wilson(20, 40)
    assert lo < 0.5 < hi


def test_rate_ignores_unscored_rows():
    rows = [{"x": True}, {"x": False}, {"x": None}, {}]
    r = run.rate(rows, "x")
    assert (r["k"], r["n"]) == (1, 2) and r["rate"] == 0.5
    assert run.rate([{"x": None}], "x") is None


def test_the_committed_questions_are_valid_and_honestly_labelled():
    questions = json.loads((ROOT / "evaluation" / "independent" / "questions.json").read_text(encoding="utf-8"))
    assert run.validate(questions) == []
    assert len(questions) >= 30 and {q["author"] for q in questions} <= {"human", "assistant"}


def test_validate_catches_problems():
    q = {"id": "a", "author": "human", "kind": "howto", "query": "how do I upload a blob to storage", "clouds": ["azure"]}
    assert run.validate([q]) == []
    assert run.validate([q, dict(q)])  # duplicate id
    assert run.validate([dict(q, author="friend")])
    assert run.validate([dict(q, kind="nonsense")])
    assert run.validate([dict(q, clouds=["mars"])])
