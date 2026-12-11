"""Export real fixture API responses for the TypeScript contract checks, offline."""

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.evaluations import EvaluationIdentity, EvaluationSources, app_router, get_caller, router
from src.services.litellm_provider import official_connections
from src.services.observability_access import CallerContext
from tests.fixtures.f05.runtime import benchmark_request, build_runtime, regression_request


def export_contract():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.include_router(app_router, prefix="/api/v1")
    runtime = build_runtime()
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
    identity = EvaluationIdentity("fixture_admin", CallerContext(role="platform_admin"))
    app.dependency_overrides[get_caller] = lambda: identity
    root = "/api/v1/admin/evaluations"
    records = {}

    def record(key, response, expected=200):
        assert response.status_code == expected, (key, response.status_code, response.text)
        records[key] = response.json() if expected != 204 else None
        return records[key]

    with TestClient(app) as client:
        page = record("datasets", client.get(root + "/datasets?limit=1"))
        record("datasets_next", client.get(root + "/datasets", params={"limit": 1, "cursor": page["next_cursor"]}))
        original = runtime.repository.dataset("team_synthetic", "development_fixture_v1")
        body = original.model_dump(mode="json", exclude_computed_fields=True, exclude={"status", "created_at", "published_at"})
        body["version"] = "client_fixture_v1"
        record("dataset_draft", client.post(root + "/datasets", json=body), 201)
        record("dataset_published", client.post(root + "/datasets/team_synthetic/versions/client_fixture_v1/publish"))
        payload = benchmark_request().model_dump(mode="json")
        accepted = record("accepted", client.post(root + "/runs", json=payload, headers={"Idempotency-Key": "client_retry"}), 202)
        run_id = accepted["run_id"]
        record("pending", client.get(root + "/runs/" + run_id))
        runtime.repository.claim(run_id)
        record("running", client.get(root + "/runs/" + run_id))
        runtime.repository.release(run_id)
        runtime.runner.work(run_id)
        completed = record("completed", client.get(root + "/runs/" + run_id))
        record("accepted_retry", client.post(root + "/runs", json=payload, headers={"Idempotency-Key": "client_retry"}), 202)
        record("conflict", client.post(root + "/runs", json={**payload, "repetitions": 2}, headers={"Idempotency-Key": "client_retry"}), 409)
        record("invalid", client.post(root + "/runs", json={**payload, "repetitions": 0}), 422)
        record("cases", client.get(root + "/runs/" + run_id + "/cases?limit=1"))
        record("export", client.get(root + "/runs/" + run_id + "/export"))
        report_id = completed["report"]["report_id"]
        report_root = root + "/reports/" + report_id
        record("grant", client.post(report_root + "/shares", json={"application_id": "app_001"}), 201)
        record("publication", client.post(report_root + "/quality-publications", json={
            "application_id": "app_001", "model_id": "model_balanced", "strategy": "intelligent_router",
            "rubric_version": "rubric_fixture_v1", "publication_policy_version": "quality_router_fixture_v1",
        }), 201)
        identity = EvaluationIdentity("fixture_engineer", CallerContext(role="ai_engineer", application_ids={"app_001"}))
        app_path = "/api/v1/applications/app_001/evaluation-reports/" + report_id
        record("app_report", client.get(app_path))
        record("app_cases", client.get(app_path + "/cases"))
        record("app_export", client.get(app_path + "/export"))
        record("not_found", client.get(app_path.replace("app_001", "app_002")), 404)
        record("forbidden", client.post(root + "/runs", json=payload), 403)
        identity = EvaluationIdentity("fixture_admin", CallerContext(role="platform_admin"))
        record("revoked", client.delete(report_root + "/shares/app_001"), 204)
        failed = client.post(root + "/runs", json=payload).json()
        runtime.repository.fail(failed["run_id"])
        record("failed", client.get(root + "/runs/" + failed["run_id"]))
        for scenario in ("pass", "fail", "insufficient_data"):
            runtime = build_runtime(scenario=scenario)
            app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner)
            run = runtime.runner.submit(regression_request(), actor_id="fixture_admin")
            runtime.runner.work(run.run_id)
            record("regression_" + scenario, client.get(root + "/runs/" + run.run_id))
        identity = None
        record("unauthorized", client.get(root + "/datasets"), 401)
    records["run_input"] = payload
    records["provider_vendors"] = official_connections()
    return records


if __name__ == "__main__":
    print(json.dumps(export_contract(), ensure_ascii=True))
