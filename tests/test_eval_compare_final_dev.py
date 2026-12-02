from decimal import Decimal

from eval.compare_final_dev import gate
from eval.outcomes import Outcome


def test_gate_blocks_strength_conclusion_on_thin_coverage():
    ids = [str(i) for i in range(10)]
    cheap = {cid: Outcome("wrong", generator_cost=Decimal(".1")) for cid in ids}
    strong = {cid: Outcome("correct" if cid == "1" else "not_run", generator_cost=Decimal(".2")) for cid in ids}
    result = gate(cheap, strong, ids)
    assert result["coverage"] == .1
    assert result["bootstrap95"] == [1, 1]
    assert not result["strong_gate_passed"] and result["fixed_luna_g_core"] is None


def test_gate_uses_pair_quality_and_cost():
    ids = [str(i) for i in range(10)]
    cheap = {cid: Outcome("correct", generator_cost=Decimal(".1")) for cid in ids}
    strong = {cid: Outcome("correct", generator_cost=Decimal(".2")) for cid in ids}
    result = gate(cheap, strong, ids)
    assert result["conclusive"] and result["fixed_luna_g_core"] is True
    assert not result["strong_gate_passed"]
    assert not gate(cheap, strong, ids, judge_ready=False)["conclusive"]
