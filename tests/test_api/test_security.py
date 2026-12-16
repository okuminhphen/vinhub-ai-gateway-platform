"""CORS của backend: kiểm tra cấu hình production và preflight chỉ cho đúng method/header client dùng."""

import pytest
from fastapi.testclient import TestClient

from src.core.security import parse_cors_origins, validate_cors_origins
from src.main import app


@pytest.mark.parametrize("value", [
    "", " , ", "*", "https://*.example.org", "http://dashboard.example.org",
    "https://dashboard.example.org/path", "ftp://dashboard.example.org",
])
def test_production_rejects_unsafe_cors_origins(value):
    with pytest.raises(RuntimeError):
        validate_cors_origins(parse_cors_origins(value), "production")


@pytest.mark.parametrize("value", [
    "https://dashboard.example.org", "https://a.example.org,https://b.example.org/",
    "http://localhost:3000", "http://127.0.0.1:3000",
])
def test_production_accepts_https_and_loopback_origins(value):
    validate_cors_origins(parse_cors_origins(value), "production")


def test_other_environments_skip_cors_validation():
    validate_cors_origins(parse_cors_origins("*"), "development")


def _preflight(client, method, headers):
    return client.options("/api/v1/applications", headers={
        "Origin": "http://localhost:3000",
        "Access-Control-Request-Method": method,
        "Access-Control-Request-Headers": headers,
    })


def test_preflight_allows_the_headers_and_methods_the_dashboard_sends():
    client = TestClient(app)
    for method in ("GET", "POST", "PATCH", "DELETE"):
        reply = _preflight(client, method, "authorization,content-type,idempotency-key,x-gateway-cache")
        assert reply.status_code == 200
        assert reply.headers["access-control-allow-origin"] == "http://localhost:3000"
        assert "access-control-allow-credentials" not in reply.headers


def test_preflight_rejects_other_methods_headers_and_origins():
    client = TestClient(app)
    assert _preflight(client, "PUT", "authorization").status_code == 400
    assert _preflight(client, "GET", "x-api-key").status_code == 400
    other = client.options("/api/v1/applications", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET",
    })
    assert "access-control-allow-origin" not in other.headers
