from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.evaluation import Coverage, Measurement, RunRequest
from tests.fixtures.f05.runtime import benchmark_request, build_runtime


def test_fallback_classifier_prices_zero_missing_and_percentiles():
    runtime = build_runtime()
    run = runtime.runner.submit(benchmark_request(), actor_id="admin")
    runtime.runner.work(run.run_id)
    completed = runtime.repository.run(run.run_id)
    rows = runtime.repository.results(run.run_id)
    fallback = next(row for row in rows if row.case_id == "dev_1" and row.strategy == "intelligent_router")
    assert len(fallback.attempts) == 2 and len(fallback.auxiliary_calls) == 1
    assert fallback.cost.value == Decimal("0.005175")
    assert fallback.latency.value == 11620
    zero = next(row for row in rows if row.case_id == "dev_2" and row.strategy == "intelligent_router")
    assert zero.cost.value == 0 and zero.latency.value == 0 and zero.quality.value == 0
    missing = next(row for row in rows if row.case_id == "dev_3" and row.strategy == "intelligent_router")
    assert missing.cost.value is None and missing.cost.reason == "INCOMPLETE_BILLING"
    last = next(row for row in rows if row.case_id == "dev_4" and row.strategy == "intelligent_router")
    assert last.cost.value == Decimal("0.00032") and last.latency.value is None
    baseline, candidate = completed.report.results
    assert baseline.total_cost_usd == Decimal("0.0054")
    assert candidate.total_cost_usd == Decimal("0.005495")
    assert candidate.quality_score == pytest.approx(2/3)
    assert candidate.zero_score_cases == 1
    assert missing.quality.value is None
    assert candidate.success_rate == .75 and candidate.total_cases == 4
    assert candidate.coverage.cost == Coverage(available=3, expected=4)
    assert candidate.coverage.latency == Coverage(available=3, expected=4)
    assert candidate.coverage.cost_calls == Coverage(available=5, expected=6)
    assert candidate.p50_latency_ms == 120 and candidate.p95_latency_ms == 11620
    assert completed.report.quality_delta == pytest.approx(-1/3)
    assert completed.report.paired_quality == Coverage(available=3, expected=4)
    assert candidate.judge_cost_usd is None
    saved = completed.report.model_dump_json()
    runtime.runner.prices = ()
    runtime.runner.rubric = runtime.runner.rubric.model_copy(update={"scorer_version": "changed"})
    assert runtime.repository.run(run.run_id).report.model_dump_json() == saved


def test_measurement_schema_missing_is_distinct_from_zero():
    assert Measurement(value=0, source="fixture").value == 0
    for body in ({"value": None, "source": "fixture"}, {"value": -1, "source": "fixture"},
                 {"value": "NaN", "source": "fixture"}):
        with pytest.raises(ValidationError):
            Measurement.model_validate(body)
    with pytest.raises(ValidationError):
        Coverage(available=2, expected=1)
    with pytest.raises(ValidationError):
        RunRequest(kind="invalid")


def test_report_bindings_and_result_keys_are_validated():
    from src.models.evaluation import CaseResult, Report
    from src.services.evaluation_reports import build_report
    from src.services.evaluation_repository import EvaluationConflictError

    runtime = build_runtime()
    run = runtime.runner.submit(benchmark_request(), actor_id="admin")
    runtime.runner.work(run.run_id)
    completed = runtime.repository.run(run.run_id)
    rows = runtime.repository.results(run.run_id)
    assert completed.report.execution_settings == run.settings
    assert completed.report.baseline == run.baseline and completed.report.candidate == run.candidate
    assert completed.report.price_snapshot == run.prices
    assert rows[0].actual_model_revision == "fixture_v1"
    with pytest.raises(ValidationError):
        completed.report.results = ()
    for changes in ({"repetition": 0}, {"outcome": "pending"}, {"strategy": "unknown"}):
        with pytest.raises(ValidationError):
            CaseResult.model_validate({**rows[0].model_dump(exclude_computed_fields=True), **changes})
    with pytest.raises(ValidationError):
        Report.model_validate({**completed.report.model_dump(exclude_computed_fields=True),
                               "results": [completed.report.results[0], completed.report.results[0]]})
    with pytest.raises(ValueError):
        build_report(run, (*rows[:-1], rows[0]), runtime.clock())
    with pytest.raises(EvaluationConflictError):
        runtime.repository.save_result(rows[0].model_copy(update={"response": "overwrite"}))


def test_partial_usage_and_judge_overhead_stay_separate():
    from src.models.evaluation import ExecutionOutcome
    from src.services.evaluation_reports import build_report, price_execution

    runtime = build_runtime()
    run = runtime.runner.submit(benchmark_request(), actor_id="admin")
    runtime.runner.work(run.run_id)
    rows = runtime.repository.results(run.run_id)
    base = rows[0]
    outcome = ExecutionOutcome(outcome="success", attempts=base.attempts,
                               auxiliary_calls=(base.attempts[0].model_copy(update={"usage": None}),), billing_complete=True)
    cost, coverage, _, _ = price_execution(outcome, run.prices)
    assert cost.value is None and coverage == Coverage(available=1, expected=2)
    report = build_report(run, (base.model_copy(update={"judge_cost_usd": Decimal("10")}), *rows[1:]), runtime.clock())
    assert report.results[0].judge_cost_usd == 10
    assert report.results[0].total_cost_usd == Decimal("0.0054")
    assert report.results[0].p95_latency_ms == 1000
