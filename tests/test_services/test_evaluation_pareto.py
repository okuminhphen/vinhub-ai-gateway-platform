from datetime import UTC, datetime
from decimal import Decimal

from src.models.evaluation import Coverage, MetricSource, ParetoPoint, StrategySummary, SummaryCoverage
from src.services.evaluation_reports import _pareto_exclusions, mark_dominated


def point(identifier, cost, latency, quality):
    covered = Coverage(available=1, expected=1)
    return ParetoPoint(
        report_id=identifier, run_id=identifier, strategy="fixed_model",
        snapshot_hash="a" * 64, configuration="model_fixture", completed_at=datetime.now(UTC), status="frontier",
        summary=StrategySummary(
            strategy="fixed_model", quality_score=quality, total_cost_usd=Decimal(cost),
            average_latency_ms=latency, p50_latency_ms=latency, p95_latency_ms=latency,
            success_rate=1, total_cases=1, successful_cases=1, failed_cases=0, routing_distribution=(),
            source=MetricSource(execution="fixture", quality="rubric_fixture", latency="fixture"),
            coverage=SummaryCoverage(quality=covered, cost=covered, latency=covered, cost_calls=covered),
        ),
    )


def test_pareto_minimizes_cost_and_p95_maximizes_quality_and_preserves_ties():
    fastest = point("fast", "2", 100, 0.8)
    cheapest = point("cheap", "0", 200, 0.9)
    identical = point("tie", "0", 200, 0.9)
    dominated = point("dominated", "3", 100, 0.8)
    lower_quality = point("weaker", "2", 100, 0.7)
    better_quality = point("quality", "2", 100, 0.85)
    excluded = point("incompatible", "0", 0, 1).model_copy(update={"status": "excluded"})
    result = {row.report_id: row for row in mark_dominated(
        (better_quality, fastest, cheapest, identical, dominated, lower_quality, excluded)
    )}
    assert {row.report_id for row in result.values() if row.status == "frontier"} == {"cheap", "tie", "quality"}
    assert result["weaker"].dominated_by.report_id == "quality"
    assert result["dominated"].dominated_by.report_id == "quality"
    assert result["incompatible"].status == "excluded"


def test_pareto_excludes_missing_and_partial_measurements_but_accepts_measured_zero():
    valid = point("zero", "0", 0, 0).summary
    assert _pareto_exclusions(valid, True) == ()
    incomplete = valid.coverage.model_copy(update={"quality": Coverage(available=0, expected=1)})
    missing = valid.model_copy(update={
        "coverage": incomplete, "quality_score": None, "failed_cases": 1, "execution_errors": {"PROVIDER_ERROR": 1},
    })
    assert _pareto_exclusions(missing, False) == (
        "INCOMPATIBLE_BENCHMARK", "MISSING_METRIC", "INCOMPLETE_COVERAGE", "EXECUTION_ERROR",
    )
