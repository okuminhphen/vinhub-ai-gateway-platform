"""Management API contract with server-side fixture identities."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.evaluations import EvaluationIdentity, EvaluationSources, app_router, get_caller, router
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_repository import InMemoryEvaluationRepository
from src.services.observability_access import CallerContext


@pytest.fixture
def evaluation_api():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.include_router(app_router, prefix="/api/v1")
    app.state.evaluation_sources = EvaluationSources(DatasetService(InMemoryEvaluationRepository()))
    with TestClient(app) as client:
        yield app, client


def authenticate(app, role="platform_admin", subject="fixture_admin"):
    app.dependency_overrides[get_caller] = lambda: EvaluationIdentity(subject, CallerContext(role=role))


def test_dataset_auth_before_storage(evaluation_api):
    app, client = evaluation_api
    path = "/api/v1/admin/evaluations/datasets"
    assert client.get(path).status_code == 401
    authenticate(app, "ai_engineer")
    assert client.get(path).status_code == 403
    assert client.post(path, json={}).status_code == 403


@pytest.mark.parametrize(("origin", "status"), [("http://127.0.0.1:3015", 200), ("https://example.test", 400)])
def test_preview_cors_for_browser_submission(origin, status):
    from tests.fixtures.f05.preview import create_preview

    with TestClient(create_preview()) as client:
        response = client.options(
            "/api/v1/admin/evaluations/runs",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
            },
        )
    assert response.status_code == status
    assert response.headers.get("access-control-allow-origin") == (origin if status == 200 else None)


def test_admin_publish_metadata_conflict_and_no_heldout_content(evaluation_api, f05_samples):
    app, client = evaluation_api
    authenticate(app)
    path = "/api/v1/admin/evaluations/datasets"
    for manifest in f05_samples["datasets"]:
        response = client.post(path, json=manifest)
        assert response.status_code == 201, response.text
        assert "cases" not in response.json()
        publish = path + f"/{manifest['dataset_id']}/versions/{manifest['version']}/publish"
        first = client.post(publish)
        assert first.status_code == 200
        assert first.json() == client.post(publish).json()
    page1 = client.get(path, params={"limit": 1}).json()
    page2 = client.get(path, params={"limit": 1, "cursor": page1["next_cursor"]}).json()
    assert page1["items"][0]["version"] != page2["items"][0]["version"]
    assert page2["next_cursor"] is None
    assert "Synthetic" not in str(page1) + str(page2)
    modified = {**f05_samples["datasets"][0], "license_ref": "other"}
    assert client.post(path, json=modified).status_code == 409


def test_dataset_validation_safe_errors(evaluation_api, f05_samples):
    app, client = evaluation_api
    authenticate(app)
    path = "/api/v1/admin/evaluations/datasets"
    assert client.get(path, params={"limit": 0}).status_code == 422
    assert client.get(path, params={"cursor": "garbage"}).status_code == 422
    assert client.post(path, json={**f05_samples["datasets"][0], "status": "published"}).status_code == 422
    assert client.post(path + "/unknown/versions/v1/publish").status_code == 404
    response = client.post(path, json={"credential": "private-canary"})
    assert response.status_code == 422 and "private-canary" not in response.text


def test_live_run_reports_egress_denial_without_dispatch(evaluation_api, monkeypatch):
    from src.config import Settings
    from src.services import live_evaluation
    from src.services.active_gateway import ActiveRoutingSettings
    from src.services.evaluation_runner import EvaluationRunner
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    app, client = evaluation_api
    runtime = build_runtime()
    resolver = live_evaluation.LiveEvaluationResolver(Settings(), ActiveRoutingSettings(external_egress_app_ids="app_enabled"))
    runner = EvaluationRunner.for_live(runtime.runner.repository, resolver, runtime.runner.scorer)
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runner, auto_work=True)
    authenticate(app)
    monkeypatch.setattr(live_evaluation, "read_candidate_snapshot", lambda *_: SimpleNamespace(
        snapshot=SimpleNamespace(application_id="private-canary-app"),
    ))
    monkeypatch.setattr(runner, "work", lambda _run_id: pytest.fail("Denied run must not dispatch"))

    body = benchmark_request().model_dump(mode="json") | {"execution_profile": "live_f01_v1"}
    response = client.post("/api/v1/admin/evaluations/runs", json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_EVALUATION"
    assert response.json()["error"]["details"] == {"reason": "APP_EGRESS_DENIED"}
    assert "private-canary-app" not in response.text


def test_run_submission_lifecycle_idempotency_and_auth(evaluation_api):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    path = "/api/v1/admin/evaluations/runs"
    body = benchmark_request().model_dump(mode="json")
    assert client.post(path, json=body).status_code == 401
    authenticate(app, "ai_engineer")
    assert client.post(path, json=body).status_code == 403
    authenticate(app)
    first = client.post(path, json=body, headers={"Idempotency-Key": "retry_1"})
    assert first.status_code == 202 and first.json()["status"] == "pending"
    run_id = first.json()["run_id"]
    assert not runtime.executor.calls
    assert client.post(path, json=body, headers={"Idempotency-Key": "retry_1"}).json() == first.json()
    assert client.post(path, json={**body, "repetitions": 2}, headers={"Idempotency-Key": "retry_1"}).status_code == 409
    pending = client.get(path + "/" + run_id).json()
    assert pending["progress"] == {"completed_pairs": 0, "expected_pairs": 4}
    assert pending["report"] is None
    runtime.runner.work(run_id)
    done = client.get(path + "/" + run_id).json()
    assert done["status"] == "completed" and done["progress"]["completed_pairs"] == 4
    assert len(done["report"]["results"]) == 2 and done["report"]["regression"] is None
    assert done["report"]["eligible_for_production"] is False
    assert "Synthetic" not in str(done) and "answer-" not in str(done)
    assert client.get(path + "/unknown").status_code == 404
    assert client.post(path, json={**body, "execution_profile": "live"}).status_code == 400
    assert client.post(path, json={**body, "eligible_for_production": True}).status_code == 422
    assert client.post(path, json={**body, "repetitions": 0}).status_code == 422
    assert client.post(path, json={**body, "strategies": ["fixed_model", "fixed_model"]}).status_code == 422
    authenticate(app, subject="different_admin")
    other = client.post(path, json=body, headers={"Idempotency-Key": "retry_1"})
    assert other.json()["run_id"] != run_id


def test_running_progress_counts_complete_pairs_in_one_pass(evaluation_api, monkeypatch):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    class MeasuredRows(tuple):
        traversals = 0

        def __iter__(self):
            self.traversals += 1
            return super().__iter__()

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    authenticate(app)
    path = "/api/v1/admin/evaluations/runs"
    response = client.post(path, json=benchmark_request(repetitions=2).model_dump(mode="json"))
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    repository = runtime.runner.repository
    assert repository.claim(run_id)
    run = repository.run(run_id)
    first, second = run.dataset.cases[:2]
    for case, strategy, repetition in (
        (first, "fixed_model", 1),
        (first, "intelligent_router", 1),
        (first, "intelligent_router", 2),
        (second, "fixed_model", 1),
    ):
        repository.save_result(runtime.runner._execute(run, case, strategy, repetition))
    rows = MeasuredRows(repository.results(run_id))
    monkeypatch.setattr(repository, "results", lambda _: rows)

    progress = client.get(f"{path}/{run_id}")

    assert progress.status_code == 200
    assert progress.json()["status"] == "running"
    assert progress.json()["progress"] == {"completed_pairs": 1, "expected_pairs": 8}
    assert rows.traversals == 1


def test_preview_auth_does_not_enable_main_auth():
    from src.main import app
    from tests.fixtures.f05.preview import create_preview

    with TestClient(create_preview()) as client:
        assert client.get("/api/v1/admin/evaluations/datasets").status_code == 401
        assert client.get("/api/v1/admin/evaluations/datasets", headers={"Authorization": "Bearer f05-preview-admin"}).status_code == 200
    with TestClient(app) as client:
        assert client.get("/api/v1/admin/evaluations/datasets", headers={"Authorization": "Bearer f05-preview-admin"}).status_code == 401


def test_config_creation_approval_immutability_and_roles(evaluation_api, f05_samples):
    app, client = evaluation_api
    root = "/api/v1/admin/evaluations"
    payloads = {
        "rubrics": {**f05_samples["configs"]["rubric"], "version": "rubric_new_v1", "status": "draft"},
        "criteria": {key: value for key, value in f05_samples["configs"]["criteria"].items() if key != "approved_at"},
    }
    payloads["criteria"].update(version="criteria_new_v1", status="draft")
    for resource, payload in payloads.items():
        app.dependency_overrides.clear()
        path = root + "/" + resource
        approve = path + "/" + payload["version"] + "/approve"
        assert client.post(path, json=payload).status_code == 401
        authenticate(app, "ai_engineer")
        assert client.post(path, json=payload).status_code == 403
        assert client.post(approve).status_code == 403
        authenticate(app)
        first = client.post(path, json=payload)
        assert first.status_code == 201, first.text
        assert client.post(path, json=payload).json() == first.json()
        approved = client.post(approve)
        assert approved.status_code == 200 and approved.json()["status"] == "approved"
        assert approved.json()["approved_at"] is not None
        assert client.post(approve).json() == approved.json()
        assert client.post(path, json=payload).status_code == 409
        assert client.post(path, json={**payload, "status": "approved"}).status_code == 422
        assert client.post(path, json={**payload, "eligible_for_production": True}).status_code == 422


def test_judge_approval_requires_trusted_calibration(evaluation_api, f05_samples):
    from src.models.evaluation import CalibrationApproval

    app, client = evaluation_api
    authenticate(app)
    repository = app.state.evaluation_sources.datasets.repository
    payload = {**f05_samples["configs"]["rubric"], "status": "draft", "version": "judge_v1",
               "scorer_type": "judge", "scorer_version": "judge_revision_v1", "calibration_ref": "calibration_v1"}
    root = "/api/v1/admin/evaluations/rubrics"
    assert client.post(root, json=payload).status_code == 201
    assert client.post(root + "/judge_v1/approve").status_code == 400
    repository.put_config("calibration", "calibration_v1", CalibrationApproval(
        reference="calibration_v1", scorer_version="judge_revision_v1", approved_at=repository.clock()))
    assert client.post(root + "/judge_v1/approve").status_code == 200


def test_newly_approved_versions_are_runnable_and_frozen(evaluation_api, f05_samples):
    from tests.fixtures.f05.runtime import build_runtime, regression_request

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    authenticate(app)
    root = "/api/v1/admin/evaluations"
    for resource, kind in (("rubrics", "rubric"), ("criteria", "criteria")):
        payload = {key: value for key, value in f05_samples["configs"][kind].items() if key not in {"status", "approved_at"}}
        payload["version"] = kind + "_fixture_v2"
        assert client.post(root + "/" + resource, json=payload).status_code == 201
        assert client.post(root + "/" + resource + "/" + payload["version"] + "/approve").status_code == 200
    body = regression_request(rubric_version="rubric_fixture_v2", criteria_version="criteria_fixture_v2").model_dump(mode="json")
    response = client.post(root + "/runs", json=body)
    assert response.status_code == 202, response.text
    runtime.runner.work(response.json()["run_id"])
    view = client.get(root + "/runs/" + response.json()["run_id"]).json()
    assert view["regression"]["status"] == "pass"
    assert view["evidence"]["binding"]["rubric_version"] == "rubric_fixture_v2"
    assert view["evidence"]["binding"]["criteria_version"] == "criteria_fixture_v2"


@pytest.mark.parametrize(("scenario", "expected"), [("pass", "pass"), ("fail", "fail"), ("insufficient_data", "insufficient_data")])
def test_regression_api_reports_gate_without_heldout_content(evaluation_api, scenario, expected):
    from tests.fixtures.f05.runtime import build_runtime, regression_request

    app, client = evaluation_api
    runtime = build_runtime(scenario=scenario)
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    authenticate(app)
    path = "/api/v1/admin/evaluations/runs"
    body = regression_request().model_dump(mode="json")
    accepted = client.post(path, json=body)
    assert accepted.status_code == 202, accepted.text
    run_id = accepted.json()["run_id"]
    assert client.get(path + "/" + run_id).json()["evidence"] is None
    runtime.runner.work(run_id)
    view = client.get(path + "/" + run_id).json()
    assert view["regression"]["status"] == expected
    assert view["evidence"]["eligible_for_production"] is False
    assert view["report"]["valid_until"] == view["evidence"]["valid_until"]
    assert "answer-" not in str(view) and "Synthetic held" not in str(view)
    for change in ({"criteria_version": None}, {"criteria_version": "missing"}, {"execution_profile": "live"},
                   {"dataset_version": "development_fixture_v1"}):
        assert client.post(path, json={**body, **change}).status_code == 400
    authenticate(app, "ai_engineer")
    assert client.get(path + "/" + run_id).status_code == 403


def test_report_share_projection_exports_and_revoke_block_cross_app(evaluation_api):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    run = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    report_id = runtime.repository.run(run.run_id).report.report_id
    share = "/api/v1/admin/evaluations/reports/" + report_id + "/shares"
    app_a = "/api/v1/applications/app_001/evaluation-reports/" + report_id
    assert client.post(share, json={"application_id": "app_001"}).status_code == 401
    authenticate(app)
    for application_id in ("app_001", "app_002"):
        response = client.post(share, json={"application_id": application_id})
        assert response.status_code == 201, response.text
        assert client.post(share, json={"application_id": application_id}).json() == response.json()
    app.dependency_overrides[get_caller] = lambda: EvaluationIdentity("engineer_a", CallerContext(role="ai_engineer", application_ids={"app_001"}))
    view = client.get(app_a)
    assert view.status_code == 200, view.text
    assert view.json()["results"][0]["total_cases"] == 2
    for path in (app_a, app_a + "/export", app_a + "/cases"):
        response = client.get(path)
        assert response.status_code == 200, response.text
        assert "app_002" not in response.text and "dev_3" not in response.text
        assert client.get(path.replace("app_001", "app_002")).status_code == 404
    assert client.get(app_a + "/cases/dev_3", params={"strategy": "fixed_model"}).status_code == 404
    assert client.get(app_a, params={"application_id": "app_002"}).status_code == 422
    assert client.post(share, json={"application_id": "app_002"}).status_code == 403
    authenticate(app)
    assert client.delete(share + "/app_001").status_code == 204
    app.dependency_overrides[get_caller] = lambda: EvaluationIdentity("engineer_a", CallerContext(role="ai_engineer", application_ids={"app_001"}))
    for path in (app_a, app_a + "/export", app_a + "/cases"):
        assert client.get(path).status_code == 404


def test_admin_report_filters_cases_cursor_and_heldout_export(evaluation_api):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    authenticate(app)
    root = "/api/v1/admin/evaluations/runs/"
    run = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    view = client.get(root + run.run_id, params={"outcome": "error"})
    assert view.status_code == 200, view.text
    error_result = view.json()["analysis"]["results"][1]
    assert error_result["total_cases"] == 1 and error_result["zero_score_cases"] is None
    unfiltered = client.get(root + run.run_id)
    assert unfiltered.status_code == 200, unfiltered.text
    assert unfiltered.json()["analysis"]["results"][1]["zero_score_cases"] == 1
    first = client.get(root + run.run_id + "/cases", params={"limit": 1}).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = client.get(root + run.run_id + "/cases", params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert first["items"][0]["request_id"] != second["items"][0]["request_id"]
    assert client.get(root + run.run_id + "/cases", params={"cursor": "bad"}).status_code == 422
    assert client.get(root + run.run_id + "/cases", params={"limit": 101}).status_code == 422
    heldout = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(heldout.run_id)
    for suffix in ("/cases", "/export", "/cases/held_1?strategy=fixed_model"):
        response = client.get(root + heldout.run_id + suffix)
        assert response.status_code == 200, response.text
        assert "answer-" not in response.text and "Synthetic held" not in response.text


def test_quality_publication_is_admin_only_shared_versioned_and_idempotent(evaluation_api):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    run = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    runtime.runner.work(run.run_id)
    report_id = runtime.repository.run(run.run_id).report.report_id
    root = "/api/v1/admin/evaluations/reports/" + report_id
    body = {"application_id": "app_001", "model_id": "model_balanced", "strategy": "intelligent_router",
            "rubric_version": "rubric_fixture_v1", "publication_policy_version": "quality_router_fixture_v1"}
    assert client.post(root + "/quality-publications", json=body).status_code == 401
    authenticate(app, "ai_engineer")
    assert client.post(root + "/quality-publications", json=body).status_code == 403
    authenticate(app)
    assert client.post(root + "/quality-publications", json=body).status_code == 404
    assert client.post(root + "/shares", json={"application_id": "app_001"}).status_code == 201
    first = client.post(root + "/quality-publications", json=body)
    assert first.status_code == 201, first.text
    assert first.json()["score"] == "0.5"
    assert client.post(root + "/quality-publications", json=body).json() == first.json()
    assert client.post(root + "/quality-publications", json={**body, "score": 1}).status_code == 422
    assert client.post(root + "/quality-publications", json={**body, "rubric_version": "wrong"}).status_code == 400
    assert client.post(root + "/quality-publications", json={**body, "publication_policy_version": "unknown"}).status_code == 400
    assert client.delete(root + "/shares/app_001").status_code == 204
    assert client.post(root + "/quality-publications", json=body).status_code == 404
    held = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
    runtime.runner.work(held.run_id)
    held_report = runtime.repository.run(held.run_id).report.report_id
    assert client.post("/api/v1/admin/evaluations/reports/" + held_report + "/quality-publications", json=body).status_code == 400


@pytest.fixture
def f02_evaluation_api(monkeypatch):
    from src.api.deps import get_store
    from src.main import app
    from tests.fixtures.f05.preview import create_preview
    from tests.fixtures.f05.runtime import benchmark_request

    fixture_app = create_preview(with_f02=True)
    store = fixture_app.state.fixture_store
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)
    monkeypatch.setattr(app.state, "evaluation_sources", fixture_app.state.evaluation_sources, raising=False)

    with TestClient(app) as client:
        def login(email, password):
            result = client.post("/api/v1/auth/login", json={"email": email, "password": password})
            assert result.status_code == 200, result.text
            return {"Authorization": "Bearer " + result.json()["access_token"]}

        admin = login("admin@example.test", "admin-pass-123")
        engineer_a = login("engineer.a@example.test", "engineer-a-pass")
        engineer_b = login("engineer.b@example.test", "engineer-b-pass")

        def app_for(headers):
            response = client.get("/api/v1/applications", headers=headers)
            assert response.status_code == 200 and len(response.json()) == 1
            return response.json()[0]["id"]

        app_a, app_b = app_for(engineer_a), app_for(engineer_b)
        assert app_a != app_b
        accepted = client.post(
            "/api/v1/admin/evaluations/runs", headers=admin, json=benchmark_request().model_dump(mode="json"),
        )
        assert accepted.status_code == 202, accepted.text
        run_id = accepted.json()["run_id"]
        result = client.get(f"/api/v1/admin/evaluations/runs/{run_id}", headers=admin)
        assert result.status_code == 200 and result.json()["status"] == "completed"
        report = result.json()["report"]
        assert report["eligible_for_production"] is False
        report_id = report["report_id"]
        yield client, store, admin, engineer_a, engineer_b, app_a, app_b, report_id


def test_f02_session_protects_admin_actions(f02_evaluation_api):
    client, _, admin, engineer_a, engineer_b, app_a, _, report_id = f02_evaluation_api
    datasets = "/api/v1/admin/evaluations/datasets"
    share = f"/api/v1/admin/evaluations/reports/{report_id}/shares"
    assert client.get(datasets).status_code == 401
    assert client.get(datasets, headers={"Authorization": "Bearer forged"}).status_code == 401
    assert client.get(datasets, headers=admin).status_code == 200
    for engineer in (engineer_a, engineer_b):
        assert client.get(datasets, headers=engineer).status_code == 403
        assert client.post(share, headers=engineer, json={"application_id": app_a}).status_code == 403
        assert client.delete(f"{share}/{app_a}", headers=engineer).status_code == 403


def test_f02_report_requires_both_application_membership_and_active_share(f02_evaluation_api):
    client, store, admin, engineer_a, engineer_b, app_a, app_b, report_id = f02_evaluation_api
    share = f"/api/v1/admin/evaluations/reports/{report_id}/shares"
    root_a = f"/api/v1/applications/{app_a}/evaluation-reports/{report_id}"
    root_b = f"/api/v1/applications/{app_b}/evaluation-reports/{report_id}"
    assert client.get(root_a).status_code == 401
    assert client.get(root_a, headers=engineer_a).status_code == 404
    assert client.get(root_b, headers=engineer_b).status_code == 404
    for app_id in (app_a, app_b):
        assert client.post(share, headers=admin, json={"application_id": app_id}).status_code == 201
    for root, own, other, app_id, other_id, case in (
        (root_a, engineer_a, engineer_b, app_a, app_b, "dev_1"),
        (root_b, engineer_b, engineer_a, app_b, app_a, "dev_3"),
    ):
        for segment in ("", "/cases", "/export", f"/cases/{case}?strategy=fixed_model"):
            result = client.get(root + segment, headers=own)
            assert result.status_code == 200, result.text
            assert other_id not in result.text
            forbidden = client.get(root + segment, headers=other)
            assert forbidden.status_code == 404
            missing = client.get(root.replace(app_id, "app_missing") + segment, headers=other)
            assert missing.status_code == 404
            assert forbidden.json()["error"] == missing.json()["error"]
        assert client.get(root, headers=own).json()["application_ids"] == [app_id]
        foreign_case = "dev_3" if case == "dev_1" else "dev_1"
        assert client.get(root + f"/cases/{foreign_case}?strategy=fixed_model", headers=own).status_code == 404

    user_a = client.get("/api/v1/auth/me", headers=engineer_a).json()["id"]
    assert store.members.pop((app_a, user_a)).can_read
    for segment in ("", "/cases", "/export", "/cases/dev_1?strategy=fixed_model"):
        assert client.get(root_a + segment, headers=engineer_a).status_code == 404
        assert client.get(root_a + segment, headers=admin).status_code == 200
    assert client.get(root_b, headers=engineer_b).status_code == 200


def test_f02_admin_revocation_removes_report_case_and_export_access(f02_evaluation_api):
    client, _, admin, engineer_a, engineer_b, app_a, app_b, report_id = f02_evaluation_api
    share = f"/api/v1/admin/evaluations/reports/{report_id}/shares"
    root_a = f"/api/v1/applications/{app_a}/evaluation-reports/{report_id}"
    root_b = f"/api/v1/applications/{app_b}/evaluation-reports/{report_id}"
    for app_id in (app_a, app_b):
        assert client.post(share, headers=admin, json={"application_id": app_id}).status_code == 201
    assert client.get(root_a, headers=engineer_a).status_code == 200
    assert client.delete(f"{share}/{app_a}", headers=admin).status_code == 204
    for segment in ("", "/cases", "/export", "/cases/dev_1?strategy=fixed_model"):
        assert client.get(root_a + segment, headers=engineer_a).status_code == 404
        assert client.get(root_a + segment, headers=admin).status_code == 200
    assert client.get(root_b, headers=engineer_b).status_code == 200


@pytest.fixture
def pareto_reports(evaluation_api):
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    reports = []
    for repetitions in (1, 1, 2):
        request = benchmark_request().model_copy(update={"repetitions": repetitions})
        run = runtime.runner.submit(request, actor_id="fixture_admin")
        assert runtime.runner.work(run.run_id)
        reports.append(runtime.repository.run(run.run_id).report)
    return app, client, reports


def test_pareto_admin_comparison_accepts_ties_and_labels_incompatible_report(pareto_reports):
    app, client, (anchor, equal, other) = pareto_reports
    url = f"/api/v1/admin/evaluations/runs/{anchor.run_id}/pareto"
    assert client.get(url).status_code == 401
    authenticate(app, "ai_engineer")
    assert client.get(url).status_code == 403
    authenticate(app)
    response = client.get(url, params=[("compare", equal.report_id), ("compare", other.report_id)])
    assert response.status_code == 200, response.text
    points = response.json()["points"]
    assert {point["report_id"] for point in points} == {anchor.report_id, equal.report_id, other.report_id}
    statuses = {
        report.report_id: [point["status"] for point in points if point["report_id"] == report.report_id]
        for report in (anchor, equal)
    }
    assert statuses[anchor.report_id] == statuses[equal.report_id]
    assert any(point["status"] == "frontier" for point in points)
    assert all("INCOMPATIBLE_BENCHMARK" in point["exclusions"] for point in points
               if point["report_id"] == other.report_id)
    assert all("response" not in point and "case_ids" not in point for point in points)


def test_pareto_engineer_scope_and_revocation_apply_to_every_selected_report(pareto_reports):
    app, client, (anchor, equal, _) = pareto_reports
    authenticate(app)
    routes = {r.report_id: f"/api/v1/admin/evaluations/reports/{r.report_id}/shares" for r in (anchor, equal)}
    assert client.post(routes[anchor.report_id], json={"application_id": "app_001"}).status_code == 201
    assert client.post(routes[equal.report_id], json={"application_id": "app_002"}).status_code == 201

    def engineer():
        app.dependency_overrides[get_caller] = lambda: EvaluationIdentity(
            "engineer_a", CallerContext(role="ai_engineer", application_ids={"app_001"})
        )

    path = f"/api/v1/applications/app_001/evaluation-reports/{anchor.report_id}/pareto"
    engineer()
    local = client.get(path, params={"compare": equal.report_id})
    assert local.status_code == 200
    assert equal.report_id not in local.text and "app_002" not in local.text
    assert all(p["summary"]["total_cases"] == 2 for p in local.json()["points"])
    assert client.get(path.replace("app_001", "app_002")).status_code == 404

    authenticate(app)
    assert client.post(routes[equal.report_id], json={"application_id": "app_001"}).status_code == 201
    engineer()
    assert equal.report_id in client.get(path, params={"compare": equal.report_id}).text
    authenticate(app)
    assert client.delete(routes[equal.report_id] + "/app_001").status_code == 204
    assert client.delete(routes[anchor.report_id] + "/app_001").status_code == 204
    engineer()
    assert client.get(path).status_code == 404


def test_pareto_rejects_regression_anchor_and_bounds_comparison(pareto_reports):
    from tests.fixtures.f05.runtime import regression_request

    app, client, (anchor, _, _) = pareto_reports
    authenticate(app)
    runtime = app.state.evaluation_sources.runner
    run = runtime.submit(regression_request(), actor_id="fixture_admin")
    assert runtime.work(run.run_id)
    assert client.get(f"/api/v1/admin/evaluations/runs/{run.run_id}/pareto").status_code == 400
    url = f"/api/v1/admin/evaluations/runs/{anchor.run_id}/pareto"
    assert client.get(url, params=[("compare", f"report_{i}") for i in range(9)]).status_code == 422


@pytest.fixture
def resumable_run(evaluation_api):
    """Run mà worker đã chết: có claim, chưa xong."""
    from tests.fixtures.f05.runtime import benchmark_request, build_runtime

    app, client = evaluation_api
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)
    run = runtime.runner.submit(benchmark_request(), actor_id="fixture_admin")
    assert runtime.repository.claim(run.run_id)
    return app, client, runtime, f"/api/v1/admin/evaluations/runs/{run.run_id}"


def test_resume_is_admin_only(resumable_run):
    app, client, runtime, path = resumable_run
    runtime.clock.advance(120_001)
    assert client.post(path + "/resume").status_code == 401
    authenticate(app, "ai_engineer")
    denied = client.post(path + "/resume")
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "FORBIDDEN"
    assert not runtime.executor.calls


def test_resume_rejects_live_claim_then_finishes_a_stale_run(resumable_run):
    app, client, runtime, path = resumable_run
    authenticate(app)
    assert client.get(path).json()["resumable"] is False
    busy = client.post(path + "/resume")
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "CONFLICT"
    assert not runtime.executor.calls

    runtime.clock.advance(120_001)
    assert client.get(path).json()["resumable"] is True
    accepted = client.post(path + "/resume")
    assert accepted.status_code == 202
    assert accepted.json() == {"run_id": path.rsplit("/", 1)[1], "status": "running"}
    done = client.get(path).json()  # TestClient chạy background task trước khi trả response
    assert done["status"] == "completed" and done["resumable"] is False
    assert len(runtime.executor.calls) == 8

    assert client.post(path + "/resume").status_code == 409
    assert len(runtime.executor.calls) == 8
    assert client.post("/api/v1/admin/evaluations/runs/unknown/resume").status_code == 404


@pytest.mark.parametrize(("infrastructure", "status"), [(True, 202), (False, 409)])
def test_resume_only_reopens_infrastructure_failures(resumable_run, infrastructure, status):
    app, client, runtime, path = resumable_run
    authenticate(app)
    run_id = path.rsplit("/", 1)[1]
    runtime.repository.fail(run_id, resumable=infrastructure)
    runtime.repository.release(run_id)
    assert client.get(path).json()["resumable"] is infrastructure
    assert client.post(path + "/resume").status_code == status
    assert client.get(path).json()["status"] == ("completed" if infrastructure else "failed")


@pytest.mark.parametrize("kind", ["rubrics", "criteria"])
def test_approval_uses_authenticated_admin_only(evaluation_api, f05_samples, kind):
    app, client = evaluation_api
    authenticate(app, subject="admin_fixture")
    config = f05_samples["configs"]["rubric" if kind == "rubrics" else "criteria"]
    config = {key: value for key, value in config.items() if key not in {"status", "approved_at"}}
    base = f"/api/v1/admin/evaluations/{kind}"
    assert client.post(base, json={**config, "approved_by": "forged"}).status_code == 422
    created = client.post(base, json=config)
    assert created.status_code == 201, created.text
    url = f"{base}/{config['version']}/approve"
    assert client.post(url, json={"approved_by": "forged"}).status_code == 422
    authenticate(app, "ai_engineer")
    assert client.post(url).status_code == 403
    authenticate(app, subject="admin_fixture")
    approved = client.post(url)
    assert approved.status_code == 200, approved.text
    assert approved.json()["approved_by"] == "admin_fixture"
    authenticate(app, subject="other_admin")
    assert client.post(url).json()["approved_by"] == "admin_fixture"
