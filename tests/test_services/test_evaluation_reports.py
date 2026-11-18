"""Scoped report queries must filter authorization before every aggregate or lookup."""

from decimal import Decimal

import pytest

from src.models.evaluation import ReportFilters
from src.services.evaluation_reports import ReportService
from src.services.evaluation_repository import EvaluationConflictError
from src.services.observability_access import CallerContext, NotFoundError
from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request

ADMIN = CallerContext(role="platform_admin")
ENGINEER_A = CallerContext(role="ai_engineer", application_ids={"app_001"})
ENGINEER_B = CallerContext(role="ai_engineer", application_ids={"app_002"})


def completed(*, heldout=False):
    runtime = build_runtime()
    run = runtime.runner.submit(regression_request() if heldout else benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    return runtime, runtime.repository.run(run.run_id)


def shared_reports():
    runtime, run = completed()
    service = ReportService(runtime.repository, runtime.clock)
    for app in ("app_001", "app_002"):
        service.share(ADMIN, run.report.report_id, app, actor_id="fixture_admin")
    return runtime, run, service


def test_share_idempotency_revoke_and_no_cross_app_aggregate():
    runtime, run, service = shared_reports()
    report_id = run.report.report_id
    first = service.share(ADMIN, report_id, "app_001", actor_id="fixture_admin")
    assert service.share(ADMIN, report_id, "app_001", actor_id="fixture_admin") == first
    view = service.query(ENGINEER_A, report_id, application_id="app_001")
    assert [summary.total_cases for summary in view.results] == [2, 2]
    assert view.results[1].quality_score == .5 and view.results[1].success_rate == 1
    assert view.application_ids == ("app_001",) and view.is_app_projection
    assert "app_002" not in view.model_dump_json()
    assert "dev_3" not in view.model_dump_json() and "dev_4" not in view.model_dump_json()
    assert "effective_config" not in view.model_dump_json()
    for caller, app in ((ENGINEER_A, "app_002"), (ENGINEER_B, "app_001")):
        with pytest.raises(NotFoundError):
            service.query(caller, report_id, application_id=app)
        with pytest.raises(NotFoundError):
            service.export(caller, report_id, application_id=app)
    service.revoke(ADMIN, report_id, "app_001")
    with pytest.raises(NotFoundError):
        service.query(ENGINEER_A, report_id, application_id="app_001")
    assert service.query(ENGINEER_B, report_id, application_id="app_002").results[0].total_cases == 2
    restored = service.share(ADMIN, report_id, "app_001", actor_id="fixture_admin")
    assert restored.grant_id != first.grant_id
    assert runtime.repository.run(run.run_id).report == run.report


def test_pending_and_unknown_app_cannot_be_shared():
    runtime = build_runtime()
    service = ReportService(runtime.repository, runtime.clock)
    pending = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    with pytest.raises(NotFoundError):
        service.share(ADMIN, "report_" + pending.run_id, "app_001", actor_id="fixture_admin")
    runtime.runner.work(pending.run_id)
    with pytest.raises(NotFoundError):
        service.share(ADMIN, runtime.repository.run(pending.run_id).report.report_id, "other", actor_id="fixture_admin")


def test_filters_denominators_na_groups_and_supporting_refs():
    _, run, service = shared_reports()
    report_id = run.report.report_id
    view = service.query(ADMIN, report_id, filters=ReportFilters(task_type="summary", strategy="intelligent_router"))
    assert view.results[0].total_cases == 0 and view.results[0].quality_score is None
    assert view.results[0].success_rate is None
    assert view.results[1].total_cases == 2 and view.results[1].quality_score == .5
    assert view.results[1].coverage.latency.available == 1
    missing = service.query(ENGINEER_B, report_id, application_id="app_002",
                            filters=ReportFilters(task_type="summary", strategy="intelligent_router"))
    assert missing.results[1].p95_latency_ms is None
    assert missing.results[1].coverage.latency.available == 0
    errors = service.query(ADMIN, report_id, filters=ReportFilters(outcome="error"))
    assert errors.results[1].total_cases == 1 and errors.results[1].quality_score is None
    assert errors.results[1].total_cost_usd is None
    actual = service.query(ADMIN, report_id, filters=ReportFilters(model_id="model_balanced"))
    assert actual.results[1].total_cases == 3 and actual.results[0].total_cases == 0
    difficulty = service.query(ADMIN, report_id, group_by="difficulty")
    assert {group.value for group in difficulty.groups} == {"hard", "easy"}
    assert all(insight.case_refs for insight in view.insights)
    assert all(ref.case_id in {"dev_2", "dev_4"} for insight in view.insights for ref in insight.case_refs)


def test_model_cost_attribution_never_assigns_fallback_quality_to_timeout_model():
    _, run, service = shared_reports()
    view = service.query(ENGINEER_A, run.report.report_id, application_id="app_001", group_by="actual_model",
                         filters=ReportFilters(strategy="intelligent_router"))
    groups = {group.value: group for group in view.groups}
    assert groups["model_strong"].response_metrics.total_cases == 0
    assert groups["model_strong"].response_metrics.quality_score is None
    assert groups["model_strong"].attempt_cost_usd == Decimal("0.000975")
    assert groups["model_balanced"].response_metrics.total_cases == 2
    assert groups["model_balanced"].response_metrics.quality_score == .5
    assert sum(group.attempt_cost_usd or Decimal(0) for group in groups.values()) == Decimal("0.005175")


def test_cursor_ties_reapply_scope_and_case_lookup_and_export():
    _, run, service = shared_reports()
    report_id = run.report.report_id
    first = service.cases(ADMIN, report_id, limit=1)
    assert first.next_cursor
    seen, cursor = [], None
    while True:
        page = service.cases(ENGINEER_A, report_id, application_id="app_001", limit=1, cursor=cursor)
        seen += [(row["case_id"], row["strategy"], row["repetition"]) for row in page.items]
        cursor = page.next_cursor
        if cursor is None:
            break
    assert len(seen) == len(set(seen)) == 4
    other_cursor = service.cases(ENGINEER_A, report_id, application_id="app_001", limit=1, cursor=first.next_cursor)
    assert all(item["case_id"] in {"dev_1", "dev_2"} for item in other_cursor.items)
    with pytest.raises(NotFoundError):
        service.case(ENGINEER_A, report_id, "dev_3", "fixed_model", 1, application_id="app_001")
    with pytest.raises(NotFoundError):
        service.case(ENGINEER_A, report_id, "missing", "fixed_model", 1, application_id="app_001")
    export = service.export(ENGINEER_A, report_id, application_id="app_001")
    assert len(export["cases"]) == 4
    assert "dev_3" not in str(export) and "app_002" not in str(export)


def test_heldout_management_exports_hide_content_and_sharing_needs_policy():
    runtime, run = completed(heldout=True)
    service = ReportService(runtime.repository, runtime.clock)
    export = service.export(ADMIN, run.report.report_id)
    for secret in ("answer-", "Synthetic held", "reference", "messages"):
        assert secret not in str(export)
    with pytest.raises(EvaluationConflictError):
        service.share(ADMIN, run.report.report_id, "app_001", actor_id="fixture_admin")
