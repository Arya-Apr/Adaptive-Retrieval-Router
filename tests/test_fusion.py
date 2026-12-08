from adaptive_router.retrieval.fusion import rrf


def test_rrf_rewards_agreement_over_a_single_first_place():
    # b is 2nd in both lists (2/62); a and c are each 1st in only one list (1/61)
    fused = [d for d, _ in rrf([["a", "b"], ["c", "b"]], k=60)]
    assert fused == ["b", "a", "c"]


def test_rrf_formula_and_determinism():
    scores = dict(rrf([["x", "y"], ["y"]], k=60))
    assert abs(scores["x"] - 1 / 61) < 1e-12
    assert abs(scores["y"] - (1 / 62 + 1 / 61)) < 1e-12
    # ties break by first appearance, so repeated calls give an identical order
    assert rrf([["p"], ["q"]]) == rrf([["p"], ["q"]])
    assert [d for d, _ in rrf([["p"], ["q"]])] == ["p", "q"]


def test_rrf_handles_empty_inputs():
    assert rrf([]) == []
    assert rrf([[], ["a"]]) == [("a", 1 / 61)]
