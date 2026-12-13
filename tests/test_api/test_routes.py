import pytest

from src.main import app
from src.services.smart_routing.irt_router import IrtRouterError


@pytest.mark.asyncio
async def test_health(client, monkeypatch):
    monkeypatch.setenv("APP_COMMIT_SHA", "abc1234")
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["commit_sha"] == "abc1234"
    assert "router_configured" in body


@pytest.mark.asyncio
async def test_health_router_reports_unconfigured_ok_and_unavailable(client):
    previous = getattr(app.state, "irt_router_client", None)
    if hasattr(app.state, "irt_router_client"):
        del app.state.irt_router_client
    try:
        res_unconfigured = await client.get("/health/router")
        assert res_unconfigured.status_code == 503
        assert res_unconfigured.json()["status"] == "unconfigured"

        class _HealthyRouter:
            async def health(self):
                return {"order_cheap_to_expensive": ["a", "b"], "disabled_models": []}

        app.state.irt_router_client = _HealthyRouter()
        res_ok = await client.get("/health/router")
        assert res_ok.status_code == 200
        assert res_ok.json() == {"status": "ok", "models_count": 2, "disabled_models": []}

        class _DownRouter:
            async def health(self):
                raise IrtRouterError("ConnectError")

        app.state.irt_router_client = _DownRouter()
        res_down = await client.get("/health/router")
        assert res_down.status_code == 503
        assert res_down.json() == {"status": "unavailable", "reason": "ConnectError"}
    finally:
        if previous is None:
            if hasattr(app.state, "irt_router_client"):
                del app.state.irt_router_client
        else:
            app.state.irt_router_client = previous


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/api/v1/chat"),
    ("POST", "/api/v1/chat/resume"),
    ("GET", "/api/v1/status"),
])
async def test_removed_chat_routes_are_not_registered(client, method, path):
    response = await client.request(method, path)
    assert response.status_code == 404
