"""Quality provenance, publication, and F04 projection without cross-app leakage."""

from datetime import timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError

from src.models.evaluation import QualityModelBinding, QualityObservation, QualityPublicationRequest, content_hash
from src.services.evaluation_quality import QualityService
from src.services.evaluation_reports import ReportService
from src.services.evaluation_repository import EvaluationValidationError
from src.services.observability_access import CallerContext, NotFoundError
from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request

ADMIN = CallerContext(role="platform_admin")
ENGINEER_A = CallerContext(role="ai_engineer", application_ids={"app_001"})


def publish_request(**changes):
    return QualityPublicationRequest.model_validate({
        "application_id": "app_001", "model_id": "model_balanced", "strategy": "intelligent_router",
        "rubric_version": "rubric_fixture_v1", "publication_policy_version": "quality_router_fixture_v1", **changes,
    })


def bindings():
    return tuple(QualityModelBinding(application_id=app, model_id=model, revision="fixture_v1",
        configuration_hash=content_hash({"model_id": model, "revision": "fixture_v1"}))
        for app in ("app_001", "app_002") for model in ("model_strong", "model_balanced"))


def setup_quality(*, configure=None, heldout=False):
    runtime = build_runtime()
    if configure:
        configure(runtime)
    run = runtime.runner.submit(regression_request() if heldout else benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    run = runtime.repository.run(run.run_id)
    reports = ReportService(runtime.repository, runtime.clock)
    if not heldout:
        for app in ("app_001", "app_002"):
            reports.share(ADMIN, run.report.report_id, app, actor_id="fixture_admin")
    return runtime, run, reports, QualityService(runtime.repository, runtime.clock)


def test_publication_idempotency_provenance_scope_and_final_model_only():
    runtime, run, _, service = setup_quality()
    observation = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    assert service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin") == observation
    assert observation.score == Decimal("0.5") and observation.coverage.available == observation.coverage.expected == 2
    assert observation.source == observation.observation_id
    assert observation.dataset_split == "development" and observation.rubric_hash == run.rubric.content_hash
    assert service.observation(ENGINEER_A, observation.source) == observation
    service.publish(ADMIN, run.report.report_id, publish_request(application_id="app_002"), actor_id="fixture_admin")
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    projected = service.resolve_quality(ENGINEER_A, {"app_001", "app_002"}, bindings(), policy, runtime.clock())
    assert len(projected) == 1
    assert projected[0].model_dump() == {
        "application_id": "app_001", "model_id": "model_balanced", "score": .5,
        "source": observation.source, "source_type": "fixture",
    }
    with pytest.raises(NotFoundError):
        service.publish(ADMIN, run.report.report_id, publish_request(model_id="model_strong"), actor_id="fixture_admin")
    with pytest.raises(NotFoundError):
        service.observation(CallerContext(role="ai_engineer", application_ids={"app_002"}), observation.source)


def test_revocation_reshare_expiry_revision_and_source_incompatibility_keep_na():
    runtime, run, reports, service = setup_quality()
    observation = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    def resolve(now, models=bindings(), selected=policy):
        return service.resolve_quality(ENGINEER_A, {"app_001"}, models, selected, now)
    assert resolve(observation.valid_until - timedelta(microseconds=1))
    assert resolve(observation.valid_until) == ()
    assert resolve(observation.evaluated_at - timedelta(microseconds=1)) == ()
    assert resolve(runtime.clock(), tuple(model.model_copy(update={"revision": "wrong"}) for model in bindings())) == ()
    assert resolve(runtime.clock(), tuple(model.model_copy(update={"configuration_hash": "0"*64}) for model in bindings())) == ()
    assert resolve(runtime.clock(), selected=policy.model_copy(update={"rubric_hash": "0"*64})) == ()
    reports.revoke(ADMIN, run.report.report_id, "app_001")
    assert resolve(runtime.clock()) == ()
    with pytest.raises(NotFoundError):
        service.observation(ENGINEER_A, observation.source)
    reports.share(ADMIN, run.report.report_id, "app_001", actor_id="fixture_admin")
    assert resolve(runtime.clock()) == ()
    fresh = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    assert fresh.observation_id != observation.observation_id
    assert resolve(runtime.clock())[0].source == fresh.source


def test_same_model_two_strategies_do_not_mix_scores_or_sources():
    def configure(runtime):
        for case_id in ("dev_1", "dev_2"):
            row = runtime.executor.outcomes[case_id, "intelligent_router"]
            row.update(actual_model="model_strong", response="wrong-answer")
            row["attempts"] = [{**row["attempts"][0], "model_id": "model_strong", "status": "success", "error_code": None}]
    runtime, run, _, service = setup_quality(configure=configure)
    fixed = service.publish(ADMIN, run.report.report_id, publish_request(model_id="model_strong", strategy="fixed_model",
                            publication_policy_version="quality_fixed_fixture_v1"), actor_id="fixture_admin")
    router = service.publish(ADMIN, run.report.report_id, publish_request(model_id="model_strong"), actor_id="fixture_admin")
    assert fixed.score == 1 and router.score == 0 and fixed.source != router.source
    for policy_version, expected in (("quality_fixed_fixture_v1", 1), ("quality_router_fixture_v1", 0)):
        policy = runtime.repository.config("quality_policy", policy_version)
        projected = service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock())
        assert len(projected) == 1 and projected[0].score == expected


def test_missing_score_coverage_wrong_rubric_and_heldout_never_publish_quality():
    def configure(runtime):
        runtime.executor.outcomes["dev_2", "intelligent_router"]["response"] = None
    runtime, run, _, service = setup_quality(configure=configure)
    observation = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    assert observation.coverage.available == 1 and observation.coverage.expected == 2
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    assert service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock()) == ()
    with pytest.raises(EvaluationValidationError):
        service.publish(ADMIN, run.report.report_id, publish_request(rubric_version="other"), actor_id="fixture_admin")
    runtime, run, _, service = setup_quality(heldout=True)
    with pytest.raises(EvaluationValidationError):
        service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")


def test_observation_schema_rejects_nan_wrong_split_missing_source_and_invalid_null():
    _, run, _, service = setup_quality()
    observation = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    body = observation.model_dump(exclude_computed_fields=True)
    for changes in ({"score": "NaN"}, {"score": -1}, {"score": 1.1}, {"source": ""},
                    {"dataset_split": "held_out"}, {"score": None}, {"source": "wrong"}):
        with pytest.raises(ValidationError):
            QualityObservation.model_validate({**body, **changes})


def test_f04_consumer_receives_only_final_model_quality_and_returns_na_after_revoke(f04_store, f04_pricing):
    from src.services.observability import metrics_by_model

    runtime, run, reports, service = setup_quality()
    service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    quality = service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock())
    metrics = {row.model_id: row for row in metrics_by_model(f04_store, ENGINEER_A, f04_pricing, quality=quality)}
    assert len(metrics["model_balanced"].quality) == 1
    assert metrics["model_balanced"].quality[0].score == .5
    assert metrics["model_strong"].quality is None
    reports.revoke(ADMIN, run.report.report_id, "app_001")
    quality = service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock())
    assert all(row.quality is None for row in metrics_by_model(f04_store, ENGINEER_A, f04_pricing, quality=quality))


def test_null_observation_is_preserved_and_never_projected():
    def configure(runtime):
        for case_id in ("dev_1", "dev_2"):
            runtime.executor.outcomes[case_id, "intelligent_router"]["response"] = None
    runtime, run, _, service = setup_quality(configure=configure)
    observation = service.publish(ADMIN, run.report.report_id, publish_request(), actor_id="fixture_admin")
    assert observation.score is None and observation.coverage.available == 0 and observation.coverage.expected == 2
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    assert service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock()) == ()


def test_latest_compatible_publication_is_selected_without_averaging_runs():
    runtime, first, reports, service = setup_quality()
    old = service.publish(ADMIN, first.report.report_id, publish_request(), actor_id="fixture_admin")
    for case_id in ("dev_1", "dev_2"):
        runtime.executor.outcomes[case_id, "intelligent_router"]["response"] = "wrong-answer"
    second = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(second.run_id)
    report_id = runtime.repository.run(second.run_id).report.report_id
    reports.share(ADMIN, report_id, "app_001", actor_id="fixture_admin")
    new = service.publish(ADMIN, report_id, publish_request(), actor_id="fixture_admin")
    policy = runtime.repository.config("quality_policy", "quality_router_fixture_v1")
    resolved = service.resolve_quality(ENGINEER_A, {"app_001"}, bindings(), policy, runtime.clock())
    assert old.score == Decimal("0.5") and new.score == 0
    assert len(resolved) == 1 and resolved[0].score == 0 and resolved[0].source == new.source
