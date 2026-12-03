"""Shared per-case metrics for paired dev replay and Pair 2 held-out runs."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from itertools import chain
from math import lcm
from random import Random

ZERO = Fraction(0)
ONE = Fraction(1)
HALF = Fraction(1, 2)
FIXED = ("fixed_cheap", "fixed_strong")
ROUTERS = ("rules_only", "classifier_prod", "rules_best", "llm_luna", "embedding_best")
STRATEGIES = (*FIXED, *ROUTERS)


@dataclass(frozen=True)
class Measurement:
    correct: bool
    cost: Decimal | None
    router_cost: Decimal | None
    latency_ms: float | None
    router_ms: float | None
    strong: bool
    old_cost: Decimal | None = None
    latency_samples_ms: tuple[float, ...] = ()


Weighted = tuple[Measurement, Fraction]


def random_mix(cheap: Measurement, strong: Measurement, share: Fraction) -> tuple[Weighted, ...]:
    """Analytic expectation, independent of input content; no new provider calls."""
    if not ZERO <= share <= ONE:
        raise ValueError("Strong share must be between zero and one")
    return tuple((row, weight) for row, weight in ((cheap, ONE - share), (strong, share)) if weight)


def oracle_choice(cheap: Measurement, strong: Measurement) -> Measurement:
    candidates = [row for row in (cheap, strong) if row.correct] or [cheap, strong]
    return min(candidates, key=lambda row: row.cost if row.cost is not None else Decimal("Infinity"))


def _sum_known(rows: list[Weighted], field: str) -> tuple[Fraction, Fraction]:
    known = [(value, weight) for item, weight in rows if (value := getattr(item, field)) is not None]
    return sum((Fraction(value) * weight for value, weight in known), ZERO), sum((weight for _, weight in known), ZERO)


def _latencies(rows: list[Weighted], field: str) -> dict:
    known = sorted(
        (value + delta, weight / (len(item.latency_samples_ms) or 1))
        for item, weight in rows if (value := getattr(item, field)) is not None
        for delta in item.latency_samples_ms or (0,)
    )
    coverage = sum((weight for _, weight in known), ZERO)

    def percentile(fraction: Fraction) -> float | None:
        target = coverage * fraction
        seen = ZERO
        for value, weight in known:
            seen += weight
            if seen >= target:
                return value
        return None

    return {"p50_ms": percentile(HALF), "p95_ms": percentile(Fraction(95, 100)), "coverage": float(coverage)}


def _usd(total: Fraction) -> str:
    return str(Decimal(total.numerator) / Decimal(total.denominator))


def _bootstrap(actual: list[Fraction], control: list[Fraction]) -> list[float | None]:
    """Paired bootstrap on per-case deltas, with no rounding before inference."""
    if not actual:
        return [None, None]
    delta = [a - b for a, b in zip(actual, control, strict=True)]
    scale = lcm(*(value.denominator for value in delta))
    ticks = [int(value * scale) for value in delta]
    rng = Random(20261125)
    n = len(delta)
    draws = sorted(sum(rng.choices(ticks, k=n)) for _ in range(10_000))
    return [draws[250] / (n * scale), draws[9750] / (n * scale)]


def paired_metrics(
    outcomes: dict[str, dict[int, Measurement]], expected: int,
) -> dict:
    """Use one fixed-pair cohort. Errors count as incorrect; absent measurements do not."""
    cheap, strong = (outcomes[name] for name in FIXED)
    cohort = sorted(cheap.keys() & strong.keys())
    controls = {case: (cheap[case], strong[case]) for case in cohort}
    probabilities = {
        name: sum((Fraction(row.strong) for case, row in entries.items() if case in controls), ZERO)
        / len(controls.keys() & entries.keys())
        for name, entries in outcomes.items() if name not in FIXED and controls.keys() & entries.keys()
    }
    rows = {
        name: {case: ((row, ONE),) for case, row in entries.items() if case in controls}
        for name, entries in outcomes.items()
    }
    rows["random_50"] = {case: random_mix(*pair, HALF) for case, pair in controls.items()}
    rows["oracle"] = {case: ((oracle_choice(*pair), ONE),) for case, pair in controls.items()}
    for name, share in probabilities.items():
        rows[f"random_same_share/{name}"] = {case: random_mix(*controls[case], share) for case in rows[name]}

    metrics = {}
    for name, cases in rows.items():
        count = len(cases)
        flat = list(chain.from_iterable(cases.values()))
        correct = [sum((weight for item, weight in choices if item.correct), ZERO) for choices in cases.values()]
        reference = [Fraction(strong[case].correct) for case in cases]
        cost, cost_cases = _sum_known(flat, "cost")
        old_cost, old_cost_cases = _sum_known(flat, "old_cost")
        router_cost, router_cases = _sum_known(flat, "router_cost")
        reference_cost, reference_cases = _sum_known([(strong[case], ONE) for case in cases], "cost")
        ratio = cost / reference_cost if count and cost_cases == reference_cases == count and reference_cost else None
        share = (sum((weight for row, weight in flat if row.strong), ZERO) / count) if count else None
        bootstrap_random = None
        if name in probabilities:
            expected_random = [
                sum((weight for row, weight in random_mix(*controls[case], probabilities[name]) if row.correct), ZERO)
                for case in cases
            ]
            bootstrap_random = _bootstrap(correct, expected_random)
        difference = (sum(correct) - sum(reference)) / count if count else None
        g_core = difference >= Fraction(-5, 100) and ratio <= Fraction(70, 100) if ratio is not None else None
        metrics[name] = {
            "correct": float(sum(correct)), "cases": count,
            "accuracy_pct": float(sum(correct) * 100 / count) if count else None,
            "cost_usd": _usd(cost) if cost_cases else None, "cost_cases": float(cost_cases),
            "old_cost_usd": _usd(old_cost) if old_cost_cases else None,
            "cost_pct_strong": float(ratio * 100) if ratio is not None else None,
            "router_cost_usd": _usd(router_cost) if router_cases else None, "router_cost_cases": float(router_cases),
            "latency": _latencies(flat, "latency_ms"), "router_latency": _latencies(flat, "router_ms"),
            "strong_share_pct": float(share * 100) if share is not None else None,
            "g_core": g_core if count == expected else None, "cohort_g_core": g_core,
            "bootstrap_vs_strong": _bootstrap(correct, reference),
            "bootstrap_vs_random_same_share": bootstrap_random,
            "delta_vs_random_same_share": float((sum(correct) - sum(expected_random)) / count)
            if bootstrap_random else None,
            "beats_random_same_share": bootstrap_random[0] > 0 if bootstrap_random else None,
        }
    return metrics
