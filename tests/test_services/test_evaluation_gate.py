"""Held-out gate invariants, with fixture-only execution and a fixed clock."""

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.evaluation import GateEvidence, QualityMeasurement, content_hash
from src.services.evaluation_gate import GateRejectedError, GateResolver, evaluate_gate
from src.services.evaluation_repository import EvaluationValidationError
from tests.fixtures.f05.runtime import build_runtime, regression_request


def completed_regression(scenario="pass"):
    runtime = build_runtime(scenario=scenario)
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    return runtime, runtime.repository.run(run.run_id)


@pytest.mark.parametrize(("scenario", "status"), [("pass", "pass"), ("fail", "fail"), ("insufficient_data", "insufficient_data")])
def test_gate_scenarios_and_immutable_bindings(scenario, status):
    runtime, run = completed_regression(scenario)
    evidence = runtime.repository.evidence(run.run_id)
    assert evidence.regression.status == status
    assert len(evidence.regression.checks) == 6
    assert evidence.binding.candidate_snapshot_hash == run.candidate.snapshot_hash
    assert evidence.binding.execution_settings_hash == content_hash(run.settings)
    assert evidence.binding.dataset_content_hash == run.dataset.content_hash
    assert evidence.valid_until == run.completed_at + timedelta(hours=1)
    assert evidence.eligible_for_production is False
    assert run.report.regression == evidence.regression and run.report.evidence_id == evidence.evidence_id
    checks = {check.metric: check for check in evidence.regression.checks}
    if status == "pass":
        assert all(check.status == "pass" for check in checks.values())
        assert checks["total_cost_usd"].value == Decimal("0.005")
    if status == "fail":
        assert checks["quality_score"].value == Decimal("0.75")
        assert checks["quality_delta"].value == Decimal("-0.25")
    if status == "insufficient_data":
        assert checks["p95_latency_ms"].status == "insufficient_data"
        assert (checks["p95_latency_ms"].available, checks["p95_latency_ms"].expected) == (3, 4)
    with pytest.raises(ValidationError):
        evidence.binding = None


def test_required_violation_wins_while_missing_check_is_retained():
    runtime = build_runtime(scenario="insufficient_data")
    runtime.executor.outcomes["held_1", "intelligent_router"]["response"] = "wrong-answer"
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    regression = runtime.repository.evidence(run.run_id).regression
    assert regression.status == "fail"
    assert any(check.status == "insufficient_data" for check in regression.checks)
    assert any(check.status == "fail" for check in regression.checks)


@pytest.mark.parametrize("missing", ["quality", "cost", "latency", "safety"])
def test_missing_required_measurement_never_passes(missing):
    runtime, run = completed_regression()
    rows = list(runtime.repository.results(run.run_id))
    index = next(i for i, row in enumerate(rows) if row.strategy == "intelligent_router")
    row = rows[index]
    updates = {missing: getattr(row, missing).model_copy(update={"value": None, "reason": "NOT_MEASURED"})} if missing != "safety" else {"safety_violations": None}
    if missing == "quality":
        updates = {"quality": QualityMeasurement(value=None, source="rule_fixture_v1", reason="NO_RESPONSE")}
    rows[index] = row.model_copy(update=updates)
    evidence = evaluate_gate(run, tuple(rows), run.report)
    assert evidence.regression.status == "insufficient_data"


def test_minimum_sample_count_uses_distinct_cases_and_criteria_approval_time():
    runtime, run = completed_regression()
    rows = runtime.repository.results(run.run_id)
    for changed in (
        run.criteria.model_copy(update={"min_samples": 5}),
        run.criteria.model_copy(update={"approved_at": run.started_at + timedelta(seconds=1)}),
        run.criteria.model_copy(update={"status": "draft", "approved_at": None}),
    ):
        evidence = evaluate_gate(run.model_copy(update={"criteria": changed}), rows, run.report)
        assert evidence.regression.status == "insufficient_data"
        assert evidence.eligible_for_production is False
    runtime = build_runtime()
    run = runtime.runner.submit(regression_request(repetitions=2), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    done = runtime.repository.run(run.run_id)
    evidence = evaluate_gate(done.model_copy(update={"criteria": done.criteria.model_copy(update={"min_samples": 5})}),
                             runtime.repository.results(run.run_id), done.report)
    assert evidence.regression.status == "insufficient_data"


def test_wrong_split_admission_and_mismatched_result_bindings():
    runtime = build_runtime()
    with pytest.raises(EvaluationValidationError):
        runtime.runner.submit(regression_request(dataset_version="development_fixture_v1"), actor_id="fixture_admin")
    assert not runtime.executor.calls
    runtime, run = completed_regression()
    rows = runtime.repository.results(run.run_id)
    changed = rows[1].model_copy(update={"input_hash": "wrong"})
    evidence = evaluate_gate(run, (rows[0], changed, *rows[2:]), run.report)
    assert evidence.regression.status == "insufficient_data"
    assert "SNAPSHOT_MISMATCH" in evidence.regression.reason_codes


def test_missing_ttl_fixture_eligibility_and_expiry_revocation():
    runtime, run = completed_regression()
    evidence = runtime.repository.evidence(run.run_id)
    binding = evidence.binding
    resolver = GateResolver(runtime.repository, production=False)
    assert resolver.resolve_gate(run.run_id, binding, run.completed_at) == evidence
    for now in (evidence.valid_until, run.completed_at-timedelta(microseconds=1)):
        with pytest.raises(GateRejectedError, match="EVIDENCE_EXPIRED"):
            resolver.resolve_gate(run.run_id, binding, now)
    with pytest.raises(GateRejectedError, match="NON_PRODUCTION_SOURCE"):
        GateResolver(runtime.repository).resolve_gate(run.run_id, binding, run.completed_at)
    data = evidence.model_dump(exclude_computed_fields=True)
    assert GateEvidence.model_validate({**data, "valid_until": None}).eligible_for_production is False
    missing = evaluate_gate(run.model_copy(update={"criteria": None}), runtime.repository.results(run.run_id), run.report)
    assert missing.valid_until is None and missing.regression.status == "insufficient_data"
    with pytest.raises(ValidationError):
        GateEvidence.model_validate({**data, "eligible_for_production": True})
    revoked = runtime.repository.revoke_evidence(run.run_id, run.completed_at)
    assert runtime.repository.revoke_evidence(run.run_id, evidence.valid_until) == revoked
    assert runtime.repository.run(run.run_id).report == run.report
    with pytest.raises(GateRejectedError, match="EVIDENCE_REVOKED"):
        resolver.resolve_gate(run.run_id, binding, run.completed_at)


def test_atomic_evidence_publish_rollback_and_redelivery(monkeypatch):
    runtime = build_runtime()
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    def fail(_):
        raise OSError("artifact transaction interrupted")
    monkeypatch.setattr(runtime.repository, "before_evidence_commit", fail)
    assert runtime.runner.work(run.run_id) is False
    assert runtime.repository.run(run.run_id).status == "failed"
    assert runtime.repository.run(run.run_id).report is None
    assert runtime.repository.evidence(run.run_id) is None
    assert len(runtime.repository.results(run.run_id)) == 8
    monkeypatch.setattr(runtime.repository, "before_evidence_commit", lambda _: None)
    runtime.runner.resume(run.run_id)
    assert runtime.runner.work(run.run_id) is True
    evidence = runtime.repository.evidence(run.run_id)
    assert evidence is not None and runtime.repository.run(run.run_id).status == "completed"
    assert runtime.runner.work(run.run_id) is False
    assert runtime.repository.evidence(run.run_id) == evidence and len(runtime.executor.calls) == 8


def test_safety_violation_remains_fail_and_missing_safety_is_explicit():
    runtime = build_runtime()
    runtime.executor.outcomes["held_1", "intelligent_router"]["safety_violations"] = 1
    runtime.executor.outcomes["held_2", "intelligent_router"]["safety_violations"] = None
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    gate = runtime.repository.evidence(run.run_id).regression
    safety = next(check for check in gate.checks if check.metric == "safety_violations")
    assert gate.status == "fail" and safety.status == "fail"
    assert safety.value == 1 and safety.reason_code == "MISSING_METRIC"
    assert safety.available == 3 and safety.expected == 4


def test_global_scope_regression_passes_and_binds_global():
    runtime = build_runtime(scenario="pass")
    runtime.runner.scope = ("global",)
    runtime.runner.baseline = runtime.runner.baseline.model_copy(update={"scope": ("global",)})
    runtime.runner.candidate = runtime.runner.candidate.model_copy(update={"scope": ("global",)})
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    assert all(case.application_id != "global" for case in run.dataset.cases)
    runtime.runner.work(run.run_id)
    evidence = runtime.repository.evidence(run.run_id)
    assert evidence is not None
    assert evidence.binding.scope == ("global",)
    assert evidence.regression.status == "pass"
    assert "SCOPE_MISMATCH" not in evidence.regression.reason_codes

    wrong_runtime = build_runtime(scenario="pass")
    wrong_runtime.runner.scope = ("app_wrong",)
    with pytest.raises(EvaluationValidationError, match="exceed the resolved scope"):
        wrong_runtime.runner.submit(regression_request(), actor_id="fixture_admin")
