from decimal import Decimal

import pytest

from eval.outcomes import Outcome
from eval.run_router_value import (
    DraftThresholds,
    Matrix,
    assess,
    confidence_sweep,
    paired,
    pareto_front,
    performance_gain,
    random_arm,
)


def arm(model, statuses, cost):
    return {str(i): Outcome(status, model, Decimal(cost)) for i, status in enumerate(statuses)}


def test_sweep_reuses_labels_and_counts_classifier_cost(tmp_path):
    matrix = Matrix("heldout64", "fixture", tmp_path, [],
                    {"cheap": arm("cheap", ["wrong"], ".01"), "strong": arm("strong", ["correct"], ".04")}, (), {})
    labels = {"fixture": {"0": {"confidence": .55, "status": "low_confidence", "difficulty": "easy",
                                 "task": "general", "cost_usd": ".001"}}}
    points = confidence_sweep(labels, matrix, ["0"], "cheap", "strong")["fixture"]
    assert len(points) == 10 and points[-1]["threshold"] == .95
    assert (points[1]["correct"], Decimal(points[1]["total_cost_usd"])) == (0, Decimal(".011"))
    assert (points[2]["correct"], Decimal(points[2]["total_cost_usd"])) == (1, Decimal(".041"))


def test_random_expectations_and_simulation_on_four_cases():
    cheap = arm("cheap", ["correct", "wrong", "wrong", "wrong"], "0.01")
    strong = arm("strong", ["correct", "correct", "wrong", "correct"], "0.05")
    result = random_arm(cheap, strong, list(cheap), 1, 2)

    assert result.probabilities == {"0": 1, "1": .5, "2": 0, "3": .5}
    assert result.summary["correct"] == 2
    assert result.summary["scored_cases"] == 4
    assert result.summary["accuracy"] == .5
    assert Decimal(result.summary["total_cost_usd"]) == Decimal("0.12")
    assert result.summary["simulation95_accuracy"] == [.25, .75]
    assert result.summary["simulation95_total_cost_usd"] == pytest.approx([.04, .20])
    assert result.summary["p_strong"] == .5


@pytest.mark.parametrize(
    ("lo_strong", "saving", "lo_cheap", "lo_random", "expected"),
    [
        (-.05, .30, .01, .01, {"G-Core": True, "B": True, "C": True}),
        (-.051, .50, 0, -.01, {"G-Core": False, "B": False, "C": False}),
        (0, .299, .02, 0, {"G-Core": False, "B": True, "C": False}),
        (0, None, None, .02, {"G-Core": None, "B": None, "C": True}),
    ],
)
def test_draft_claim_boundaries(lo_strong, saving, lo_cheap, lo_random, expected):
    assert assess(lo_strong, saving, lo_cheap, lo_random, DraftThresholds()) == expected


def test_pgr_uses_same_triplets_and_requires_at_least_five_more_correct():
    cheap = arm("cheap", ["wrong"] * 7, ".01")
    strong = arm("strong", ["correct"] * 6 + ["wrong"], ".02")
    router = arm("strong", ["correct"] * 3 + ["wrong"] * 2 + ["not_run"] * 2, ".02")
    assert performance_gain(router, cheap, strong, list(cheap)) == (.6, 5)
    assert performance_gain(router, cheap, strong, list(cheap)[:4]) == (None, 4)
    assert performance_gain(router, cheap, cheap, list(cheap)) == (None, 5)


def test_provider_error_and_not_run_are_excluded_with_coverage():
    cheap = arm("cheap", ["wrong", "provider_error", "correct", "wrong"], "0.01")
    strong = arm("strong", ["correct", "correct", "correct", "correct"], "0.05")
    router = arm("strong", ["correct", "correct", "not_run", "wrong"], "0.05")
    ids = list(cheap)
    pair = paired(router, cheap, ids)
    assert (pair["cases"], pair["scored_pairs"], pair["diff_left_minus_right"]) == (4, 2, .5)

    reference = random_arm(cheap, strong, ids, 1, 2)
    assert reference.summary["scored_cases"] == 3
    assert "1" not in reference.probabilities
    pair = paired(router, reference.probabilities, ids)
    assert (pair["cases"], pair["scored_pairs"], pair["diff_left_minus_right"]) == (4, 2, 0)


def test_pareto_preserves_ties_and_excludes_unavailable_points():
    assert pareto_front({
        "cheap": (Decimal(".1"), .6),
        "tie": (Decimal(".1"), .6),
        "strong": (Decimal(".3"), .9),
        "dominated_by_cost": (Decimal(".2"), .6),
        "dominated_by_quality": (Decimal(".3"), .8),
        "incomplete": None,
    }) == {"cheap": True, "tie": True, "strong": True, "dominated_by_cost": False,
           "dominated_by_quality": False, "incomplete": None}
