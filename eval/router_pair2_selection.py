"""Select and compare Pair 2 configurations using measured dev outcomes."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction

SELECTION_RULE = {"quality_margin_pp": 3, "max_cost_pct_strong": 65, "require_positive_strong_share": True}
ELIGIBLE = "eligible"
QUALITY_FAILED = "quality_failed"
COST_FAILED = "cost_failed"
SELECTION_STATUSES = (ELIGIBLE, QUALITY_FAILED, COST_FAILED)


@dataclass(frozen=True)
class CurvePoint:
    correct: Fraction
    cost: Fraction | None
    strong_share: Fraction


def within_cost(point: CurvePoint, strong: CurvePoint, cap_pct: int) -> bool:
    return point.cost is not None and strong.cost is not None and strong.cost > 0 and point.cost * 100 <= strong.cost * cap_pct


def passes_gate(point: CurvePoint, strong: CurvePoint, cases: int, quality_pp: int, cap_pct: int) -> bool:
    return cases > 0 and (strong.correct - point.correct) * 100 <= quality_pp * cases and within_cost(point, strong, cap_pct)


def eligible(point: CurvePoint, strong: CurvePoint, cases: int) -> bool:
    return point.strong_share > 0 and passes_gate(
        point, strong, cases, SELECTION_RULE["quality_margin_pp"], SELECTION_RULE["max_cost_pct_strong"],
    )


def select(points: list[CurvePoint], strong: CurvePoint, cases: int) -> tuple[int, str]:
    """Rank by correct cases, then lower total measured cost."""
    status = ELIGIBLE
    pool = [index for index, point in enumerate(points) if eligible(point, strong, cases)]
    if not pool:
        status = QUALITY_FAILED
        pool = [index for index, point in enumerate(points)
                if within_cost(point, strong, SELECTION_RULE["max_cost_pct_strong"])]
    if not pool:
        status = COST_FAILED
        pool = list(range(len(points)))
    return min(pool, key=lambda i: (-points[i].correct, points[i].cost is None, points[i].cost)), status


def pareto(points: list[CurvePoint]) -> list[bool]:
    """Mark points with no equally cheap better or cheaper equally good alternative."""
    known = [point for point in points if point.cost is not None]
    return [
        point.cost is not None and not any(
            other.cost <= point.cost and other.correct >= point.correct
            and (other.cost < point.cost or other.correct > point.correct) for other in known
        )
        for point in points
    ]
