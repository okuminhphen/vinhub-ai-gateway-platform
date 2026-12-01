import logging

import pytest

from src.config import get_settings


async def _auth(client, email="engineer.a@example.test", password="engineer-a-pass") -> dict:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _scripted_agent(monkeypatch, decisions):
    from src.api import routes
    from tests.conftest import ScriptedReasoner, make_test_graph

    monkeypatch.setattr(routes, "agent", make_test_graph(ScriptedReasoner(decisions)))


def _final():
    from src.models.schemas import AgentDecision

    return AgentDecision(thought="t", action="final", enough_data=True, final_answer="ok")


def _email():
    from src.models.schemas import AgentDecision

    return AgentDecision(
        thought="gửi", action="tool", tool_name="send_email",
        tool_args={"to": "a@example.com", "subject": "s", "body": "b"},
    )


@pytest.mark.asyncio
async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "body"), [
    ("POST", "/api/v1/chat", {"message": "Chào"}),
    ("POST", "/api/v1/chat/resume", {"session_id": "s", "resume": "approve"}),
    ("GET", "/api/v1/status", None),
])
async def test_chat_prototype_requires_access_token(client, monkeypatch, method, path, body):
    _scripted_agent(monkeypatch, [_final()])
    response = await client.request(method, path, json=body)
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.asyncio
async def test_chat_empty_message(client):
    response = await client.post("/api/v1/chat", json={"message": ""}, headers=await _auth(client))
    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_agent_status(client):
    response = await client.get("/api/v1/status", headers=await _auth(client))
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_chat_without_session_id_gets_own_server_session(client, monkeypatch):
    _scripted_agent(monkeypatch, [_final(), _final()])
    headers = await _auth(client)

    first = (await client.post("/api/v1/chat", json={"message": "Chào"}, headers=headers)).json()
    second = (await client.post("/api/v1/chat", json={"message": "Chào"}, headers=headers)).json()

    assert first["session_id"] and second["session_id"]
    assert first["session_id"] != second["session_id"]


@pytest.mark.asyncio
async def test_client_chosen_session_id_is_not_accepted(client, monkeypatch):
    _scripted_agent(monkeypatch, [_final()])
    response = await client.post(
        "/api/v1/chat", json={"message": "Chào", "session_id": "my-own-id"}, headers=await _auth(client),
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_resume_requires_session_id(client):
    response = await client.post("/api/v1/chat/resume", json={"resume": "approve"}, headers=await _auth(client))
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_resume_surfaces_second_interrupt(client, monkeypatch):
    _scripted_agent(monkeypatch, [_email(), _email()])
    headers = await _auth(client)

    first = (await client.post("/api/v1/chat", json={"message": "Gửi 2 email"}, headers=headers)).json()
    resumed = await client.post(
        "/api/v1/chat/resume", json={"session_id": first["session_id"], "resume": "approve"}, headers=headers,
    )

    assert resumed.status_code == 200
    assert resumed.json()["response"].startswith("[CẦN PHÊ DUYỆT]")


@pytest.mark.asyncio
async def test_other_user_cannot_resume_or_continue_session(client, monkeypatch):
    _scripted_agent(monkeypatch, [_email(), _email()])
    owner = await _auth(client)
    other = await _auth(client, "engineer.b@example.test", "engineer-b-pass")
    session_id = (await client.post("/api/v1/chat", json={"message": "Gửi email"}, headers=owner)).json()["session_id"]

    resume = await client.post(
        "/api/v1/chat/resume", json={"session_id": session_id, "resume": "approve"}, headers=other,
    )
    follow_up = await client.post("/api/v1/chat", json={"message": "Tiếp", "session_id": session_id}, headers=other)

    assert resume.status_code == follow_up.status_code == 404
    assert resume.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "path", "body"), [
    ("POST", "/api/v1/chat", {"message": "Chào"}),
    ("POST", "/api/v1/chat/resume", {"session_id": "s", "resume": "approve"}),
    ("GET", "/api/v1/status", None),
])
async def test_chat_prototype_does_not_exist_in_production(client, monkeypatch, method, path, body):
    headers = await _auth(client)
    monkeypatch.setattr(get_settings(), "app_env", "production")
    for request_headers in (headers, {}):
        response = await client.request(method, path, json=body, headers=request_headers)
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.asyncio
async def test_agent_failure_uses_error_contract_without_exception_text(client, monkeypatch, caplog):
    from src.api import routes

    class Exploding:
        async def ainvoke(self, *_args, **_kwargs):
            raise RuntimeError("provider said: key sk-secret-value for mai@example.test")

    monkeypatch.setattr(routes, "agent", Exploding())
    with caplog.at_level(logging.ERROR, logger="ai20k.api"):
        response = await client.post("/api/v1/chat", json={"message": "Chào"}, headers=await _auth(client))

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "sk-secret" not in response.text and "mai@example.test" not in response.text
    assert "RuntimeError" in caplog.text and "sk-secret" not in caplog.text
