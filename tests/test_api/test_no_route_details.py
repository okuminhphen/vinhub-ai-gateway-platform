"""F01: NO_ROUTE do không còn model hợp lệ nêu lý do qua error.details (mentor 07/12, P2)."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.main import app
from src.models.routing import ModelCandidate
from src.models.routing import PolicySnapshot as LegacyRoutingSnapshot
from src.services.gateway import Gateway, RequestRouting
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.smart_routing import DynamicModelRegistry, SmartRouter, SmartRoutingObjective
from tests.fixtures.g1_integration_preview import configure_demo
from tests.test_services.test_smart_routing import MockJevClient, _seed_store_with_models

PROMPT = "nv Trần Thị Test, nội dung bí mật 0912345678"


class _Provider:
    calls = 0

    async def invoke(self, model_id, payload):
        type(self).calls += 1
        raise AssertionError("provider must not be called when no model is eligible")


def _no_eligible_gateway() -> tuple[Gateway, MockJevClient]:
    store = _seed_store_with_models()
    store.models.pop("m_c")  # chỉ còn model ngoài; app không có quyền egress
    jev = MockJevClient(lambda p: (_ for _ in ()).throw(AssertionError("Jev must not be called")))
    policy = LegacyRoutingSnapshot(
        app_id="app_1", version="policy_v1",
        models=(ModelCandidate("m_a", "prov_ext", True, 150, 600), ModelCandidate("m_b", "prov_ext", True, 2500, 10000)),
        routes={"easy": ("m_a",), "medium": ("m_a",), "hard": ("m_b",)},
        uncertain_difficulty="medium", max_latency_ms=20000, max_cost_units=10_000_000,
        allow_external_egress=False,
    )
    pricing = VersionedPricing(())

    class NoRouteGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            return RequestRouting(
                policy=policy, providers={"prov_ext": _Provider()}, pricing=pricing,
                smart_routing=SmartRoutingObjective(strategy="balanced"),
            )

    gateway = NoRouteGateway(
        policies={"app_1": policy}, providers={"prov_ext": _Provider()},
        traces=InMemoryTraceStore(), pricing=pricing,
        smart_router=SmartRouter(DynamicModelRegistry(store), jev_client=jev),
    )
    return gateway, jev


@pytest.fixture
def no_route(monkeypatch):
    monkeypatch.setattr(app, "dependency_overrides", {})
    monkeypatch.setattr(app, "state", FastAPI().state)
    configure_demo(app)
    with TestClient(app) as client:
        session = client.post(
            "/api/v1/auth/login", json={"email": "engineer.a@example.test", "password": "engineer-a-pass"}
        ).json()
        dashboard = {"Authorization": f"Bearer {session['access_token']}"}
        application = client.post("/api/v1/applications", json={"name": "No route"}, headers=dashboard).json()
        key = client.post(
            f"/api/v1/applications/{application['id']}/keys", json={"name": "Key"}, headers=dashboard
        ).json()
        gateway, jev = _no_eligible_gateway()
        app.state.gateway = gateway
        yield client, jev, dashboard, application["id"], {"Authorization": f"Bearer {key['key']}"}


def test_gateway_key_gets_reason_counts_without_model_list(no_route):
    client, jev, _, _, gateway_headers = no_route
    response = client.post(
        "/v1/chat/completions", headers=gateway_headers,
        json={"model": "auto", "messages": [{"role": "user", "content": PROMPT}]},
    )
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "NO_ROUTE"
    assert error["details"] == {"reason": "NO_ELIGIBLE_MODEL", "excluded_reasons": {"external_egress_denied": 2}}
    assert "excluded_models" not in error["details"]
    assert "2 excluded by external_egress_denied" in error["message"]
    assert "0912345678" not in response.text and "Trần Thị Test" not in response.text
    assert response.headers["x-request-id"]
    assert jev.calls == [] and _Provider.calls == 0


def test_playground_also_lists_excluded_models(no_route):
    client, jev, dashboard, app_id, _ = no_route
    response = client.post(
        f"/api/v1/applications/{app_id}/playground", headers=dashboard,
        json={"model": "auto", "messages": [{"role": "user", "content": PROMPT}]},
    )
    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "NO_ROUTE"
    details = body["error"]["details"]
    assert details["reason"] == "NO_ELIGIBLE_MODEL"
    assert details["excluded_reasons"] == {"external_egress_denied": 2}
    assert sorted(details["excluded_models"], key=lambda r: r["model_id"]) == [
        {"model_id": "m_a", "reason": "external_egress_denied"},
        {"model_id": "m_b", "reason": "external_egress_denied"},
    ]
    assert body["request_id"] and response.headers["x-request-id"] == body["request_id"]
    assert "0912345678" not in response.text
    assert jev.calls == []


def test_no_route_without_active_policy_keeps_null_details(no_route):
    client, _, _, _, gateway_headers = no_route

    class NoPolicyGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            from src.services.playground import RoutingError

            raise RoutingError(503, "NO_ROUTE", "No active routing policy for this application")

    app.state.gateway = NoPolicyGateway(
        policies={}, providers={}, traces=InMemoryTraceStore(), pricing=VersionedPricing(()),
    )
    response = client.post(
        "/v1/chat/completions", headers=gateway_headers,
        json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "NO_ROUTE"
    assert response.json()["error"].get("details") is None


def test_client_reason_labels_cover_every_backend_exclusion_code():
    """Thêm mã lý do mới ở candidate_filter mà quên bảng nhãn client thì test này đỏ."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    source = (root / "src/services/smart_routing/candidate_filter.py").read_text(encoding="utf-8")
    body = source[source.index("def _check_hard_constraints"):]
    backend = set(re.findall(r'return "([a-z_]+)"', body.split("\ndef ", 1)[0]))
    client_src = (root / "client/src/lib/noRoute.ts").read_text(encoding="utf-8")
    client = set(re.findall(r"^  ([a-z_]+): \[", client_src, flags=re.MULTILINE))
    assert len(backend) == 16
    assert backend == client
