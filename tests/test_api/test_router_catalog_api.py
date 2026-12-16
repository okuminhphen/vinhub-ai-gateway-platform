"""F01/F03: GET /api/v1/admin/router/models báo model nào router IRT chọn được cho trang Models.

Router được giả lập bằng httpx.MockTransport: không gọi mạng.
"""

from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest_asyncio

from src.applications.deps import get_store
from src.applications.service import seed_store
from src.gateway.smart_routing import DynamicModelRegistry, IrtRouter, IrtRouterClient
from src.main import app

PATH = "/api/v1/admin/router/models"


def _router_transport(*, up: bool = True) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if not up:
            return httpx.Response(503)
        if request.url.path == "/health":
            return httpx.Response(200, json={"order_cheap_to_expensive": ["luna", "sol", "nova"],
                                             "disabled_models": ["nova"]})
        if request.url.path == "/models":
            return httpx.Response(200, json={"models": [
                {"name": "luna", "api_model": "gpt-5.6-luna"},
                {"name": "sol", "api_model": "gpt-6.2-sol"},
                {"name": "nova", "api_model": "gpt-6.3-nova"},
            ]})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


def _use_router(monkeypatch, router: object | None) -> None:
    monkeypatch.setattr(app.state, "gateway", SimpleNamespace(smart_router=router), raising=False)


def _irt_router(*, up: bool = True) -> IrtRouter:
    client = IrtRouterClient("http://router.test", transport=_router_transport(up=up))
    return IrtRouter(DynamicModelRegistry(store_factory=lambda: None), client, provider_ids=("irt_openai", "irt_google"))


@pytest_asyncio.fixture
async def headers(client, monkeypatch):
    store = seed_store()
    monkeypatch.setitem(app.dependency_overrides, get_store, lambda: store)

    async def login(email: str, password: str) -> dict[str, str]:
        response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert response.status_code == 200
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    return await login("admin@example.test", "admin-pass-123"), await login("engineer.a@example.test", "engineer-a-pass")


async def test_admin_sees_router_models_in_price_order_without_disabled_ones(client, headers, monkeypatch):
    admin, _ = headers
    _use_router(monkeypatch, _irt_router())
    response = await client.get(PATH, headers=admin)
    assert response.status_code == 200
    assert response.json() == {"available": True, "provider_ids": ["irt_google", "irt_openai"],
                               "api_models": ["gpt-5.6-luna", "gpt-6.2-sol"]}


async def test_router_down_reports_unavailable_but_keeps_provider_ids(client, headers, monkeypatch):
    admin, _ = headers
    _use_router(monkeypatch, _irt_router(up=False))
    response = await client.get(PATH, headers=admin)
    assert response.status_code == 200
    assert response.json() == {"available": False, "provider_ids": ["irt_google", "irt_openai"], "api_models": []}


async def test_no_irt_router_configured_reports_unavailable(client, headers, monkeypatch):
    admin, _ = headers
    _use_router(monkeypatch, None)
    response = await client.get(PATH, headers=admin)
    assert response.status_code == 200
    assert response.json() == {"available": False, "provider_ids": [], "api_models": []}


async def test_non_admin_and_anonymous_cannot_read_router_models(client, headers, monkeypatch):
    _, engineer = headers
    _use_router(monkeypatch, _irt_router())
    assert (await client.get(PATH, headers=engineer)).status_code == 403
    assert (await client.get(PATH)).status_code == 401
