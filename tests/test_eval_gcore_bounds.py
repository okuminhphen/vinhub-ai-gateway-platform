import json
from decimal import Decimal

import pytest

from eval.gcore_bounds import Call, CostBounds, Measurement, call_bounds, evaluate_gate, read_calls, strategy_bounds


@pytest.mark.parametrize(("correct", "known", "upper", "expected"), [
    (85, "0.60", "0.70", "pass"),
    (84, "0.710", "0.75", "fail"),
    (84, "0.69", "0.71", "undetermined"),
    (83, "0.20", "0.30", "fail"),
])
def test_g_core_uses_quality_and_cost_bounds(correct, known, upper, expected):
    result = evaluate_gate(Decimal(correct), Decimal(89), 100, CostBounds(Decimal(known), Decimal(upper), 1), CostBounds(Decimal(1), Decimal(1), 0))
    assert result.status == expected


def test_uncertain_strong_uses_worst_ratio_for_each_conclusion():
    result = evaluate_gate(Decimal(90), Decimal(90), 100, CostBounds(Decimal(".71"), Decimal(".72"), 1), CostBounds(Decimal(1), Decimal("1.1"), 1))
    assert result.status == "undetermined"
    assert result.upper_pct == Decimal(72)
    assert result.lower_pct == Decimal(".71") / Decimal("1.1") * 100


def test_shared_generation_is_attributed_only_to_strategies_using_it():
    ledger = [
        Call("first", 1, "fixed_cheap", "generation", "cheap", Decimal(".02"), Decimal(".015")),
        Call("second", 1, "fixed_cheap", "generation", "cheap", Decimal(".025"), None),
        Call("third", 1, "fixed_strong", "generation", "strong", Decimal(".04"), Decimal(".03")),
        Call("classifier", 1, "router", "classifier", "classifier", Decimal(".006"), None),
    ]
    measurements = [
        Measurement(1, "fixed_cheap", False, 0, "correct"),
        Measurement(1, "fixed_strong", True, 0, "correct"),
        Measurement(1, "router", False, 2, "correct"),
        Measurement(1, "router_strong", True, 1, "correct"),
    ]
    costs = strategy_bounds(ledger, measurements, cheap="cheap", strong="strong", shared=True)
    assert costs[1, "fixed_cheap"] == CostBounds(Decimal(".015"), Decimal(".04"), 1)
    assert costs[1, "router"] == CostBounds(Decimal(".015"), Decimal(".046"), 2)
    assert costs[1, "router_strong"] == CostBounds(Decimal(".03"), Decimal(".03"), 0)


def test_shared_generation_cannot_count_owned_later_turn_twice():
    ledger = [
        Call("earlier", 1, "fixed_cheap", "generation", "cheap", Decimal(".02"), Decimal(".015")),
        Call("later", 1, "router", "generation", "cheap", Decimal(".025"), None),
    ]
    rows = [Measurement(1, "fixed_cheap", False, 0, "correct"), Measurement(1, "router", False, 1, "correct")]
    assert strategy_bounds(ledger, rows, cheap="cheap", strong="strong", shared=True)[1, "router"] == (
        CostBounds(Decimal(".015"), Decimal(".04"), 1)
    )


def test_shared_partial_history_fails_closed():
    ledger = [
        Call("first", 1, "fixed_cheap", "generation", "cheap", Decimal(".02"), Decimal(".015")),
        Call("second", 1, "fixed_cheap", "generation", "cheap", Decimal(".025"), None),
    ]
    rows = [Measurement(1, "fixed_cheap", False, 0, "correct"), Measurement(1, "router", False, 1, "correct")]
    with pytest.raises(ValueError, match="dùng chung"):
        strategy_bounds(ledger, rows, cheap="cheap", strong="strong", shared=True)


def test_budget_events_keep_settled_and_missing_costs_without_double_counting(tmp_path):
    path = tmp_path / "budget_ledger.jsonl"
    detail = {"case_number": "1", "strategy": "router", "kind": "generation", "model": "cheap"}
    events = [
        {"event": "limit", "amount": ".10"},
        {"event": "reserve", "call_id": "paid", "amount": ".020", **detail},
        {"event": "settle", "call_id": "paid", "actual": ".015"},
        {"event": "reserve", "call_id": "unreported", "amount": ".025", **detail},
    ]
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    calls = read_calls(path)
    assert call_bounds([*calls, calls[-1]]) == CostBounds(Decimal(".015"), Decimal(".040"), 1)


def test_gate_reports_when_both_quality_and_cost_fail():
    result = evaluate_gate(Decimal(82), Decimal(88), 100, CostBounds(Decimal(".71"), Decimal(".8"), 1),
                           CostBounds(Decimal(1), Decimal(1), 0))
    assert (result.status, result.reason) == ("fail", "below_quality_and_above_cost")
