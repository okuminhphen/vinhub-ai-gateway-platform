"""Tools on the production gateway: input ceiling and dispatch through the real provider adapter."""

from types import SimpleNamespace

import pytest

from src.main import app
from tests.fixtures.f01_input_limit import make_input_limit_runtime  # noqa: F401
from tests.test_api.test_gateway import pilot  # noqa: F401

TOOL = {"type": "function", "function": {"name": "lookup", "description": "x" * 900, "parameters": {"type": "object"}}}
BODY = {"model": "auto", "messages": [{"role": "user", "content": "Hi"}], "tools": [TOOL]}


@pytest.fixture
def active(pilot, input_limit_runtime, monkeypatch):  # noqa: F811
    client, _, _, app_id, _, gateway = pilot
    sent = []

    async def complete(**options):
        sent.append(options)
        call = SimpleNamespace(id="call_9", function=SimpleNamespace(name="lookup", arguments="{}"))
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=[call]), finish_reason="tool_calls")],
            usage=SimpleNamespace(prompt_tokens=1, completion_tokens=1, completion_tokens_details=None),
        )

    monkeypatch.setattr("litellm.acompletion", complete)
    monkeypatch.setattr(app.state, "gateway", input_limit_runtime.gateway())

    def post(limit):
        input_limit_runtime.save_policy(app_id, limit=limit)
        return client.post("/v1/chat/completions", headers=gateway, json=BODY)

    return post, sent


def test_active_gateway_dispatches_tools_within_its_reservation(active):
    post, sent = active
    response = post(8192)
    assert response.status_code == 200, response.text
    assert response.json()["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "lookup"
    assert sent[0]["tools"] == [TOOL]


def test_tool_definitions_count_toward_the_policy_input_limit(active):
    post, sent = active
    response = post(512)
    assert response.status_code == 400 and response.json()["error"]["code"] == "INPUT_TOO_LARGE"
    assert sent == []
