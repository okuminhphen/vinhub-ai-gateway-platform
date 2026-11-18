"""The merged application keeps the reviewed management API contracts."""

from src.main import app


def test_merged_application_exposes_all_feature_contracts():
    schema = app.openapi()
    paths = schema["paths"]
    assert "post" in paths["/api/v1/auth/login"]
    assert "post" in paths["/api/v1/applications/{app_id}/playground"]
    assert "post" in paths["/api/v1/admin/routing-policies/{policy_id}/activate"]
    assert "post" in paths["/api/v1/admin/evaluations/runs"]
    metrics = paths["/api/v1/metrics/summary"]["get"]["responses"]["200"]
    reference = metrics["content"]["application/json"]["schema"]["$ref"]
    assert "total_requests" in schema["components"]["schemas"][reference.rsplit("/", 1)[1]]["properties"]


async def test_forged_role_headers_do_not_authenticate_management_apis(client):
    headers = {"x-user-id": "admin_1", "x-user-role": "platform_admin"}
    for path in ("/api/v1/metrics/summary", "/api/v1/admin/evaluations/datasets", "/api/v1/admin/models"):
        response = await client.get(path, headers=headers)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UNAUTHORIZED"


async def test_monitoring_response_keeps_the_frontend_contract(f04_http_client):
    response = await f04_http_client.get(
        "/api/v1/metrics/summary", headers={"Authorization": "Bearer admin"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["total_requests"] == 5
    assert isinstance(body["model_distribution"], list)
    assert "daily_requests" in body
    assert "requests" not in body
