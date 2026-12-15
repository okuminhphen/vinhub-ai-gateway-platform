"""Tool calling and structured output through the public Gateway and the Playground."""

import json

import pytest

from src.models.f02 import ToolCall
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from tests.test_api.test_gateway import pilot  # noqa: F401

TOOL = {"type": "function", "function": {
    "name": "tra_cuu_don_hang", "description": "Tra cứu đơn hàng",
    "parameters": {"type": "object", "properties": {"ma_don": {"type": "string"}}, "required": ["ma_don"]},
}}
USER = {"role": "user", "content": "Đơn DH123 đâu rồi?"}
CALL = {"id": "call_1", "type": "function", "function": {"name": "tra_cuu_don_hang", "arguments": '{"ma_don": "DH123"}'}}
ASSISTANT = {"role": "assistant", "content": None, "tool_calls": [CALL]}
RESULT = {"role": "tool", "tool_call_id": "call_1", "content": '{"trang_thai": "dang giao"}'}


class Upstream:
    def __init__(self, completion):
        self.completion, self.bodies = completion, []

    async def invoke(self, _model_id, payload):
        self.bodies.append(json.loads(payload))
        return self.completion(self.bodies[-1]) if callable(self.completion) else self.completion


def answer(text="Xong", calls=()):
    return ProviderCompletion(
        text, TokenUsage(prompt_tokens=12, completion_tokens=8, total_tokens=20),
        "tool_calls" if calls else "stop", tuple(ToolCall.model_validate(call) for call in calls),
    )


def use(monkeypatch, provider, completion):
    upstream = Upstream(completion)
    monkeypatch.setattr(provider, "invoke", upstream.invoke)
    return upstream


@pytest.fixture(params=["gateway", "playground"])
def send(request, pilot):  # noqa: F811
    client, provider, dashboard, app_id, _, gateway = pilot
    path = "/v1/chat/completions" if request.param == "gateway" else f"/api/v1/applications/{app_id}/playground"
    headers = gateway if request.param == "gateway" else dashboard

    def post(**body):
        return client.post(path, headers=headers, json={"model": "auto", "messages": [USER], **body})

    return post, provider


def test_tool_call_round_trip(send, monkeypatch):
    post, provider = send
    upstream = use(monkeypatch, provider, lambda body: (
        answer("Đơn đang giao") if body["messages"][-1]["role"] == "tool" else answer("", [CALL])
    ))

    first = post(tools=[TOOL], tool_choice="auto", parallel_tool_calls=False)

    assert first.status_code == 200, first.text
    choice = first.json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"] == {"role": "assistant", "content": None, "tool_calls": [CALL]}
    assert upstream.bodies[0]["tools"] == [TOOL]
    assert upstream.bodies[0]["tool_choice"] == "auto"
    assert upstream.bodies[0]["parallel_tool_calls"] is False

    second = post(messages=[USER, choice["message"], RESULT], tools=[TOOL])

    assert second.status_code == 200, second.text
    assert second.json()["choices"][0] == {
        "index": 0, "message": {"role": "assistant", "content": "Đơn đang giao"}, "finish_reason": "stop",
    }
    assert upstream.bodies[1]["messages"] == [USER, ASSISTANT, RESULT]


def test_response_format_is_forwarded(send, monkeypatch):
    post, provider = send
    upstream = use(monkeypatch, provider, answer('{"ok": true}'))
    schema = {"type": "json_schema", "json_schema": {"name": "ket_qua", "schema": {"type": "object"}, "strict": True}}

    for output in ({"type": "json_object"}, schema):
        assert post(response_format=output).status_code == 200
        assert upstream.bodies[-1]["response_format"] == output


def test_plain_chat_payload_is_unchanged(send, monkeypatch):
    post, provider = send
    upstream = use(monkeypatch, provider, answer())

    assert post(tools=[], response_format={"type": "text"}, tool_choice="auto", parallel_tool_calls=True).status_code == 200
    assert upstream.bodies == [{"messages": [USER], "temperature": None}]


@pytest.mark.parametrize("fields", [
    {"tools": [TOOL, TOOL]},
    {"tools": [TOOL], "tool_choice": {"type": "function", "function": {"name": "khac"}}},
    {"tool_choice": "required"},
    {"messages": [USER, RESULT]},
    {"messages": [USER, ASSISTANT]},
    {"messages": [USER, ASSISTANT, USER]},
    {"messages": [USER, ASSISTANT, RESULT, RESULT]},
])
def test_inconsistent_tool_requests_stop_before_the_provider(send, monkeypatch, fields):
    post, provider = send
    upstream = use(monkeypatch, provider, answer())

    response = post(**fields)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert upstream.bodies == []


@pytest.mark.parametrize("fields", [
    {"tools": [{"type": "web_search"}]},
    {"tools": [{"type": "function", "function": {"name": "tên có dấu"}}]},
    {"response_format": {"type": "json_schema"}},
    {"messages": [USER, {"role": "tool", "content": "42"}]},
])
def test_malformed_tool_requests_are_schema_errors(send, monkeypatch, fields):
    post, provider = send
    upstream = use(monkeypatch, provider, answer())

    assert post(**fields).status_code == 422
    assert upstream.bodies == []


def test_pii_never_leaves_in_tool_fields(send, monkeypatch):
    post, provider = send
    upstream = use(monkeypatch, provider, answer())
    call = {**CALL, "function": {**CALL["function"], "arguments": '{"email": "an@example.test", "sdt": "0912345678"}'}}
    tool = {"type": "function", "function": {"name": "gui", "description": "Báo cho boss@example.test"}}

    response = post(
        messages=[USER, {**ASSISTANT, "tool_calls": [call]}, {**RESULT, "content": "khách bình@example.test 0987654321"}],
        tools=[tool],
    )

    assert response.status_code == 200, response.text
    sent = json.dumps(upstream.bodies, ensure_ascii=False)
    for value in ("an@example.test", "0912345678", "boss@example.test", "0987654321"):
        assert value not in sent
    arguments = upstream.bodies[0]["messages"][1]["tool_calls"][0]["function"]["arguments"]
    assert set(json.loads(arguments)) == {"email", "sdt"}


def test_tools_with_streaming_are_still_refused(pilot):  # noqa: F811
    client, _, _, _, _, gateway = pilot
    body = {"model": "auto", "messages": [USER], "tools": [TOOL], "stream": True}
    response = client.post("/v1/chat/completions", headers=gateway, json=body)
    assert response.status_code == 400 and response.json()["error"]["code"] == "STREAM_NOT_SUPPORTED"


def test_application_key_cannot_choose_the_routing_level(pilot):  # noqa: F811
    client, _, _, _, _, gateway = pilot
    body = {"model": "auto", "messages": [USER], "routing_mode": "dam_bao_cao"}
    assert client.post("/v1/chat/completions", headers=gateway, json=body).status_code == 422
