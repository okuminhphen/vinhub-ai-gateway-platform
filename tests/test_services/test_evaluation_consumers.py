"""F03 contract tests. The consumer and live source are explicit test doubles."""

import json
from datetime import timedelta

import pytest

from src.models.evaluation import GateBinding, GateEvidence, content_hash
from src.services.evaluation_gate import GateRejectedError, GateResolver
from src.services.observability_access import CallerContext, ForbiddenError, require_admin
from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request


def server_binding(runtime):
    """Accepted references come from the F03 server catalog, independent of evidence input."""
    candidate, baseline = runtime.runner.candidate, runtime.runner.baseline
    dataset = runtime.repository.dataset("team_synthetic", "heldout_fixture_v1")
    rubric = runtime.repository.config("rubric", "rubric_fixture_v1")
    criteria = runtime.repository.config("criteria", "criteria_fixture_v1")
    return GateBinding(
        policy_id=candidate.policy_id, policy_version=candidate.policy_version,
        candidate_snapshot_hash=candidate.snapshot_hash, scope=runtime.runner.scope,
        baseline_model_id=baseline.baseline_model_id, baseline_model_revision=baseline.model_revisions[0].revision,
        baseline_snapshot_hash=baseline.snapshot_hash, execution_settings_hash=content_hash(runtime.runner.settings),
        dataset_id=dataset.dataset_id, dataset_version=dataset.version, dataset_content_hash=dataset.content_hash,
        dataset_split=dataset.kind, rubric_version=rubric.version, rubric_hash=rubric.content_hash,
        scorer_version=rubric.scorer_version, scorer_type=rubric.scorer_type, calibration_ref=rubric.calibration_ref,
        criteria_version=criteria.version, criteria_hash=criteria.content_hash, criteria_approved_at=criteria.approved_at,
    )


class LiveSourceDouble:
    """Simulate a trusted persisted live source; this never changes the fixture repository."""
    def __init__(self, repository):
        self.repository = repository

    def gate_record(self, run_id):
        run, evidence = self.repository.gate_record(run_id)
        if evidence is None:
            return run, evidence
        live = GateEvidence.model_validate({
            **evidence.model_dump(exclude_computed_fields=True), "execution_mode": "live",
            "eligible_for_production": evidence.regression.status == "pass" and evidence.valid_until is not None,
        })
        report = run.report.model_copy(update={"execution_mode": "live", "eligible_for_production": live.eligible_for_production})
        return run.model_copy(update={"execution_mode": "live", "production_approved": True, "report": report}), live


class F03ConsumerDouble:
    def __init__(self, runtime, resolver):
        self.runtime, self.resolver = runtime, resolver
        self.active = "previous_version"
        self.changes = []

    def change(self, operation, version, run_id, *, confirm, caller, now):
        require_admin(caller)
        if not confirm:
            raise ValueError("CONFIRM_REQUIRED")
        binding = server_binding(self.runtime)
        if version != binding.policy_version:
            raise GateRejectedError("SNAPSHOT_MISMATCH")
        evidence = self.resolver.resolve_gate(run_id, binding, now)
        self.active = version
        self.changes.append((operation, version, evidence.evidence_id))


def regression(scenario="pass"):
    runtime = build_runtime(scenario=scenario)
    run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    return runtime, runtime.repository.run(run.run_id)


@pytest.mark.parametrize("operation", ["activate", "rollback"])
def test_f03_requires_admin_confirm_and_rechecks_source_for_activate_and_rollback(operation):
    runtime, run = regression()
    resolver = GateResolver(LiveSourceDouble(runtime.repository))
    consumer = F03ConsumerDouble(runtime, resolver)
    # Resolving evidence never changes the active policy.
    resolver.resolve_gate(run.run_id, server_binding(runtime), run.completed_at)
    assert consumer.active == "previous_version" and not consumer.changes
    admin = CallerContext(role="platform_admin")
    with pytest.raises(ValueError, match="CONFIRM_REQUIRED"):
        consumer.change(operation, "policy_fixture_v1", run.run_id, confirm=False, caller=admin, now=run.completed_at)
    with pytest.raises(ForbiddenError):
        consumer.change(operation, "policy_fixture_v1", run.run_id, confirm=True,
                        caller=CallerContext(role="ai_engineer"), now=run.completed_at)
    assert not consumer.changes
    with pytest.raises(GateRejectedError, match="SNAPSHOT_MISMATCH"):
        consumer.change(operation, "wrong_version", run.run_id, confirm=True, caller=admin, now=run.completed_at)
    consumer.change(operation, "policy_fixture_v1", run.run_id, confirm=True, caller=admin, now=run.completed_at)
    assert len(consumer.changes) == 1
    runtime.repository.revoke_evidence(run.run_id, run.completed_at)
    with pytest.raises(GateRejectedError, match="EVIDENCE_REVOKED"):
        consumer.change(operation, "policy_fixture_v1", run.run_id, confirm=True, caller=admin, now=run.completed_at)
    assert len(consumer.changes) == 1


@pytest.mark.parametrize("component", ["prompt_version", "safety_version", "classifier_version", "model_revision"])
def test_changing_one_effective_configuration_component_invalidates_evidence(component):
    runtime, run = regression()
    candidate = runtime.runner.candidate
    if component == "model_revision":
        revisions = (candidate.model_revisions[0].model_copy(update={"revision": "fixture_v2"}), *candidate.model_revisions[1:])
        updated = candidate.model_copy(update={"model_revisions": revisions})
    else:
        config = json.loads(candidate.effective_config)
        config[component] = "fixture_v2"
        updated = candidate.model_copy(update={"effective_config": json.dumps(config, sort_keys=True)})
    runtime.runner.candidate = updated
    with pytest.raises(GateRejectedError, match="SNAPSHOT_MISMATCH"):
        GateResolver(LiveSourceDouble(runtime.repository)).resolve_gate(run.run_id, server_binding(runtime), run.completed_at)


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("policy_version", "policy_v2", "SNAPSHOT_MISMATCH"),
    ("execution_settings_hash", "0" * 64, "SNAPSHOT_MISMATCH"),
    ("scope", ("app_001",), "SCOPE_MISMATCH"),
    ("dataset_version", "heldout_v2", "DATASET_MISMATCH"),
    ("dataset_content_hash", "0" * 64, "DATASET_MISMATCH"),
    ("dataset_split", "development", "DATASET_MISMATCH"),
    ("baseline_model_revision", "baseline_v2", "BASELINE_MISMATCH"),
    ("baseline_snapshot_hash", "0" * 64, "BASELINE_MISMATCH"),
    ("rubric_version", "rubric_v2", "SCORER_MISMATCH"),
    ("scorer_version", "scorer_v2", "SCORER_MISMATCH"),
    ("calibration_ref", "calibration_v2", "SCORER_MISMATCH"),
    ("criteria_version", "criteria_v2", "UNAPPROVED_CRITERIA"),
    ("criteria_hash", "0" * 64, "UNAPPROVED_CRITERIA"),
])
def test_f03_binding_rejections_use_safe_contract_codes(field, value, reason):
    runtime, run = regression()
    binding = server_binding(runtime).model_copy(update={field: value})
    with pytest.raises(GateRejectedError) as error:
        GateResolver(LiveSourceDouble(runtime.repository)).resolve_gate(run.run_id, binding, run.completed_at)
    assert error.value.reason_code == reason


def test_production_source_expiry_boundaries_and_missing_evidence():
    runtime, run = regression()
    binding = server_binding(runtime)
    with pytest.raises(GateRejectedError, match="NON_PRODUCTION_SOURCE"):
        GateResolver(runtime.repository).resolve_gate(run.run_id, binding, run.completed_at)
    resolver = GateResolver(LiveSourceDouble(runtime.repository))
    expiry = runtime.repository.evidence(run.run_id).valid_until
    assert resolver.resolve_gate(run.run_id, binding, expiry-timedelta(microseconds=1))
    with pytest.raises(GateRejectedError, match="EVIDENCE_EXPIRED"):
        resolver.resolve_gate(run.run_id, binding, expiry)
    with pytest.raises(GateRejectedError, match="EVIDENCE_MISSING"):
        resolver.resolve_gate("missing", binding, run.completed_at)
    pending = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    with pytest.raises(GateRejectedError, match="RUN_NOT_COMPLETED"):
        resolver.resolve_gate(pending.run_id, binding, run.completed_at)
    runtime.repository.fail(pending.run_id)
    with pytest.raises(GateRejectedError, match="RUN_NOT_COMPLETED"):
        resolver.resolve_gate(pending.run_id, binding, run.completed_at)
    assert runtime.repository.evidence(pending.run_id) is None
    benchmark = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(benchmark.run_id)
    with pytest.raises(GateRejectedError, match="NOT_REGRESSION"):
        resolver.resolve_gate(benchmark.run_id, binding, run.completed_at)
    assert runtime.repository.evidence(benchmark.run_id) is None


@pytest.mark.parametrize(("scenario", "reason"), [("fail", "GATE_FAILED"), ("insufficient_data", "INSUFFICIENT_DATA")])
def test_f03_rejects_nonpassing_gate_even_with_a_live_source_double(scenario, reason):
    runtime, run = regression(scenario)
    with pytest.raises(GateRejectedError, match=reason):
        GateResolver(LiveSourceDouble(runtime.repository)).resolve_gate(run.run_id, server_binding(runtime), run.completed_at)
