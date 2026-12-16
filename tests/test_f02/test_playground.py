import pytest

from src.applications.playground import FakeRoutingPort, RoutingError, get_routing_port
from src.main import app as fastapi_app

BODY = {"messages": [{"role": "user", "content": "Phân tích một yêu cầu hỗ trợ nội bộ"}]}


@pytest.fixture
def port():
    spy = FakeRoutingPort()
    fastapi_app.dependency_overrides[get_routing_port] = lambda: spy
    yield spy
    fastapi_app.dependency_overrides.pop(get_routing_port, None)


def _app(client, headers):
    return client.get("/api/v1/applications", headers=headers).json()[0]


def _url(app_id):
    return f"/api/v1/applications/{app_id}/playground"


def test_success_returns_completion_with_gateway_metadata(client, eng_a, port):
    app = _app(client, eng_a)
    r = client.post(_url(app["id"]), headers=eng_a, json=BODY)
    assert r.status_code == 200
    data = r.json()
    meta = data["gateway_metadata"]
    assert data["object"] == "chat.completion" and data["choices"][0]["message"]["role"] == "assistant"
    assert meta["fallback_used"] is False and meta["selected_model"] == meta["actual_model"]
    assert meta["difficulty_source"] is None
    assert r.headers["x-request-id"] == meta["request_id"] and port.calls == 1


def test_fallback_metadata_is_passed_through(client, eng_a, port):
    app = _app(client, eng_a)
    body = {"messages": [{"role": "user", "content": "[fallback] câu hỏi"}], "temperature": 0.2}
    meta = client.post(_url(app["id"]), headers=eng_a, json=body).json()["gateway_metadata"]
    assert meta["fallback_used"] is True and meta["selected_model"] != meta["actual_model"]


def test_out_of_scope_app_is_404_with_zero_routing_calls(client, eng_a, eng_b, port):
    app_b = _app(client, eng_b)
    r = client.post(_url(app_b["id"]), headers=eng_a, json=BODY)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert port.calls == 0


def test_requires_authentication(client, eng_a, port):
    app = _app(client, eng_a)
    assert client.post(_url(app["id"]), json=BODY).status_code == 401
    assert port.calls == 0


def test_disabled_app_is_409_with_zero_routing_calls(client, eng_a, port):
    app = _app(client, eng_a)
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "disabled"})
    r = client.post(_url(app["id"]), headers=eng_a, json={**BODY, "model": "model_strong"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT" and port.calls == 0
    assert client.get(_url(app["id"]) + "/models", headers=eng_a).status_code == 409


def test_playground_lists_and_accepts_a_model_in_scope(client, eng_a, port):
    path = _url(_app(client, eng_a)["id"])
    listing = client.get(path + "/models", headers=eng_a)
    assert listing.status_code == 200
    assert "model_balanced" in listing.json()["items"]
    assert port.calls == 0
    response = client.post(path, headers=eng_a, json={**BODY, "model": "model_balanced"})
    assert response.status_code == 200 and port.calls == 1
    meta = response.json()["gateway_metadata"]
    assert meta["actual_model"] == meta["selected_model"] == "model_balanced"
    assert meta["difficulty_source"] == "explicit" and meta["classification_confidence"] is None


def test_playground_lists_no_models_for_app_outside_scope(client, eng_a, eng_b, port):
    path = _url(_app(client, eng_b)["id"])
    assert client.get(path + "/models", headers=eng_a).status_code == 404 and port.calls == 0


def test_admin_can_use_any_app_playground(client, admin, eng_b, port):
    app_b = _app(client, eng_b)
    assert client.post(_url(app_b["id"]), headers=admin, json=BODY).status_code == 200


@pytest.mark.parametrize(
    "body,status",
    [
        ({"messages": [{"role": "user", "content": "   "}]}, 400),
        ({"messages": [{"role": "system", "content": "be nice"}]}, 400),
        ({"messages": []}, 422),
        ({"messages": [{"role": "user", "content": "hi"}], "stream": True}, 422),
        ({"messages": [{"role": "user", "content": "hi"}], "model": "gpt-x"}, 403),
        ({"messages": [{"role": "user", "content": "hi"}], "model": ""}, 422),
        ({"messages": [{"role": "bot", "content": "hi"}]}, 422),
        ({"messages": [{"role": "user", "content": "hi"}], "temperature": 3}, 422),
    ],
)
def test_invalid_bodies_rejected_without_routing(client, eng_a, port, body, status):
    app = _app(client, eng_a)
    assert client.post(_url(app["id"]), headers=eng_a, json=body).status_code == status
    assert port.calls == 0


def test_routing_error_maps_to_management_envelope_without_leaking_prompt(client, eng_a):
    class Failing:
        async def route(self, ctx, messages, temperature, *, model="auto"):
            raise RoutingError(502, "PROVIDER_ERROR", "Provider unavailable")

    fastapi_app.dependency_overrides[get_routing_port] = lambda: Failing()
    try:
        app = _app(client, eng_a)
        r = client.post(_url(app["id"]), headers=eng_a, json={"messages": [{"role": "user", "content": "bí mật-123"}]})
    finally:
        fastapi_app.dependency_overrides.pop(get_routing_port, None)
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "PROVIDER_ERROR" and r.json()["request_id"]
    assert "bí mật-123" not in r.text


def test_caller_context_uses_authenticated_identity_not_body(client, eng_a):
    seen = {}

    class Capture:
        async def route(self, ctx, messages, temperature, *, model="auto"):
            seen["ctx"] = ctx
            return await FakeRoutingPort().route(ctx, messages, temperature)

    fastapi_app.dependency_overrides[get_routing_port] = lambda: Capture()
    try:
        app = _app(client, eng_a)
        client.post(_url(app["id"]), headers=eng_a, json=BODY)
    finally:
        fastapi_app.dependency_overrides.pop(get_routing_port, None)
    ctx = seen["ctx"]
    assert ctx.application_id == app["id"] and ctx.source == "dashboard" and ctx.key_id is None


def test_playground_passes_the_chosen_level(client, eng_a, port, monkeypatch):
    seen = []
    route = port.route

    async def spy(ctx, *args, **kwargs):
        seen.append(ctx.routing_mode)
        return await route(ctx, *args, **kwargs)

    monkeypatch.setattr(port, "route", spy)
    path = _url(_app(client, eng_a)["id"])
    assert client.post(path, headers=eng_a, json={**BODY, "routing_mode": "tiet_kiem"}).status_code == 200
    assert client.post(path, headers=eng_a, json=BODY).status_code == 200
    assert client.post(path, headers=eng_a, json={**BODY, "routing_mode": "re_nhat"}).status_code == 422
    assert seen == ["tiet_kiem", None]


def test_compare_levels_route_checks_scope_and_support(client, eng_a, eng_b, port, monkeypatch):
    own, other = _url(_app(client, eng_a)["id"]), _url(_app(client, eng_b)["id"])
    assert client.post(own + "/levels", headers=eng_a, json=BODY).status_code == 409  # routing không hỗ trợ mức độ
    levels = [{"level": "can_bang", "model": "model_strong", "estimated_cost_usd": "0.001", "source": "irt_router"}]

    async def compare_levels(ctx, messages, *, options=None):
        return levels

    monkeypatch.setattr(port, "compare_levels", compare_levels, raising=False)
    assert client.post(other + "/levels", headers=eng_a, json=BODY).status_code == 404
    response = client.post(own + "/levels", headers=eng_a, json=BODY)
    assert response.status_code == 200 and response.json() == {"items": levels} and port.calls == 0
