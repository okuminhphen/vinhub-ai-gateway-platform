from decimal import Decimal

from eval.compare_router_families import CHEAP, STRONG, llm_profile, metrics, select, use_strong
from eval.fit_router_v2 import Sample
from eval.outcomes import Outcome


def test_llm_low_confidence_timeout_and_schema_failures_route_to_strong():
    config = {"kind": "llm", **llm_profile(CHEAP), "confidence_threshold": .65,
              "routes": {"easy": CHEAP, "medium": CHEAP, "hard": STRONG}}
    label = {"status": "ok", "confidence": .65, "latency_ms": 2500, "difficulty": "medium"}
    assert not use_strong(config, "anything", label)
    assert use_strong(config, "anything", {**label, "latency_ms": 2501})
    assert use_strong(config, "anything", {**label, "status": "invalid_schema"})
    assert use_strong(config, "anything", {**label, "confidence": .64})
    assert use_strong(config, "anything", None)


def test_same_quality_selects_cheaper_configuration_and_excludes_fixed_cheap():
    cheap = Outcome("correct", generator_cost=Decimal(".001"))
    strong = Outcome("correct", generator_cost=Decimal(".010"))
    samples = [Sample(str(i), str(i), "fixture", cheap, strong) for i in range(4)]
    zeros = [Decimal(0)] * 4
    a = ("fixed_cheap", metrics(samples, [False] * 4, zeros))
    b = ("expensive", metrics(samples, [True] * 4, zeros))
    c = ("good", metrics(samples, [True, False, False, True], zeros, paired=True))
    d = ("other", metrics(samples, [True, False, False, True], [Decimal(".001")] * 4))
    assert select([a, b, c, d]) == c
    assert c[1]["strong_share"] == .5
    assert c[1]["cost_ratio_to_strong"] == .55
    assert c[1]["bootstrap95_vs_cheap"] == [0, 0]


def test_accuracy_drives_selection_and_three_point_margin_is_inclusive():
    wrong = Outcome("wrong", generator_cost=Decimal(".001"))
    strong = Outcome("correct", generator_cost=Decimal(".010"))
    cohort = [Sample(str(i), str(i), "fixture", wrong, strong) for i in range(100)]
    zero = [Decimal(0)] * 100
    metrics_at_margin = metrics(cohort, [False] * 3 + [True] * 97, zero)
    metrics_below_margin = metrics(cohort, [False] * 4 + [True] * 96, zero)
    metrics_more_correct = metrics(cohort, [False] * 2 + [True] * 98, zero)
    assert metrics_at_margin["passes_dev_margin"]
    assert not metrics_below_margin["passes_dev_margin"]
    assert select([(1, metrics_at_margin), (2, metrics_more_correct)])[0] == 2
