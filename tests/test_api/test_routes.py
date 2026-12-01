import pytest


@pytest.mark.asyncio
async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/api/v1/chat"),
    ("POST", "/api/v1/chat/resume"),
    ("GET", "/api/v1/status"),
])
async def test_removed_chat_routes_are_not_registered(client, method, path):
    response = await client.request(method, path)
    assert response.status_code == 404
