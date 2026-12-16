"""Vòng gọi tool giữ nguyên model; câu hỏi mới của người dùng thì định tuyến lại."""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

from src.applications.playground import RoutingError
from src.gateway.prompt_routing import ProviderCallError
from src.gateway.smart_routing import DynamicModelRegistry, IrtRouter, SmartRoutingObjective
from src.models.f02 import CallerContext, ChatMessage, CompletionOptions, ToolCall
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from tests.test_services.test_irt_router import CALLER, FakeRouter, _gateway, _store

TOOL = {"type": "function", "function": {"name": "tra_don", "parameters": {"type": "object", "properties": {}}}}
OPTIONS = CompletionOptions(tools=(TOOL,))
# ID của Gemini mang chữ ký suy luận; tiền tố giữ model không được làm hỏng phần này.
CALL_ID = "call_7__thought__c2ln"
USER = ChatMessage(role="user", content="Đơn DH123 đến đâu rồi?")


class Upstream:
    def __init__(self):
        self.executed, self.payloads, self.failing = [], [], set()

    async def invoke(self, model_id, payload):
        self.executed.append(model_id)
        body = json.loads(payload)
        self.payloads.append(body)
        if model_id in self.failing:
            raise ProviderCallError("server_error", status_code=503)
        usage = TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35)
        if body["messages"][-1]["role"] == "tool":
            return ProviderCompletion("Đơn đang giao", usage, "stop")
        call = ToolCall.model_validate({"id": CALL_ID, "function": {"name": "tra_don", "arguments": "{}"}})
        return ProviderCompletion("", usage, "tool_calls", (call,))


@pytest.fixture
def world(monkeypatch):
    fake, upstream = FakeRouter(), Upstream()
    store = _store()
    for key, model in store.models.items():
        store.models[key] = model.model_copy(update={"capabilities": {**model.capabilities, "function_calling": True}})
    gateway = _gateway(IrtRouter(DynamicModelRegistry(store), fake.client()), set(), [])
    resolve = gateway._resolve

    async def with_upstream(caller, messages, at, *, max_output_tokens=None, options=None):
        routing = await resolve(caller, messages, at)
        return replace(routing, providers={key: upstream for key in routing.providers}, options=options)

    monkeypatch.setattr(gateway, "_resolve", with_upstream)
    return gateway, fake, upstream


async def ask(gateway, messages, **kwargs):
    return await gateway.route(CALLER, messages, None, options=OPTIONS, **kwargs)


def after_tool(response, *previous):
    message = response["choices"][0]["message"]
    calls = tuple(ToolCall.model_validate(call) for call in message["tool_calls"])
    return [
        *previous,
        ChatMessage(role="assistant", content=message["content"] or "", tool_calls=calls),
        *(ChatMessage(role="tool", content='{"trang_thai": "dang giao"}', tool_call_id=call.id) for call in calls),
    ]


@pytest.mark.asyncio
async def test_tool_result_stays_on_the_model_without_asking_the_router(world):
    gateway, fake, upstream = world
    first = await ask(gateway, [USER])
    fake.pick = "claude-opus-5-5"  # nếu hỏi lại router thì sẽ đổi model
    second = await ask(gateway, after_tool(first, USER))
    assert upstream.executed == ["hydrogen", "hydrogen"]
    assert len(fake.route_calls) == 1
    decision = second["gateway_metadata"]["routing_decision"]
    assert decision["decision"]["source"] == "tool_loop"
    assert second["gateway_metadata"]["routing_reason"] == "Tool loop; same model"


@pytest.mark.asyncio
async def test_new_user_message_is_routed_again(world):
    gateway, fake, upstream = world
    history = after_tool(await ask(gateway, [USER]), USER)
    fake.pick = "claude-opus-5-5"
    await ask(gateway, [*history, ChatMessage(role="assistant", content="Đang giao"), ChatMessage(role="user", content="Hoàn tiền giúp tôi")])
    assert upstream.executed == ["hydrogen", "opus"]
    assert len(fake.route_calls) == 2


@pytest.mark.asyncio
async def test_loop_keeps_the_fallback_model_that_made_the_call(world):
    gateway, fake, upstream = world
    upstream.failing = {"hydrogen"}
    first = await ask(gateway, [USER])
    upstream.failing = set()
    await ask(gateway, after_tool(first, USER))
    assert upstream.executed == ["hydrogen", "opus", "opus"]


@pytest.mark.asyncio
async def test_kept_model_error_moves_to_another_model(world):
    gateway, fake, upstream = world
    history = after_tool(await ask(gateway, [USER]), USER)
    upstream.failing = {"hydrogen"}
    second = await ask(gateway, history)
    assert second["model"] != "hydrogen"
    assert second["gateway_metadata"]["fallback_used"]


@pytest.mark.asyncio
async def test_kept_model_no_longer_allowed_is_routed_again(world):
    gateway, fake, upstream = world
    history = after_tool(await ask(gateway, [USER]), USER)
    fake.pick = "claude-opus-5-5"
    resolve = gateway._resolve

    async def without_hydrogen(*args, **kwargs):
        routing = await resolve(*args, **kwargs)
        return replace(routing, smart_routing=SmartRoutingObjective(strategy="balanced", allowed_model_ids=("opus", "haiku")))

    gateway._resolve = without_hydrogen
    await ask(gateway, history)
    assert upstream.executed[-1] == "opus"
    assert len(fake.route_calls) == 2


@pytest.mark.asyncio
async def test_unknown_call_id_is_routed(world):
    gateway, fake, upstream = world
    call = ToolCall.model_validate({"id": "call_cu", "function": {"name": "tra_don", "arguments": "{}"}})
    await ask(gateway, [USER, ChatMessage(role="assistant", content="", tool_calls=(call,)),
                        ChatMessage(role="tool", content="{}", tool_call_id="call_cu")])
    assert len(fake.route_calls) == 1


@pytest.mark.asyncio
async def test_call_id_hides_the_model_and_keeps_the_provider_signature(world):
    gateway, _, _ = world
    first = await ask(gateway, [USER])
    call_id = first["choices"][0]["message"]["tool_calls"][0]["id"]
    assert call_id.endswith(CALL_ID) and call_id != CALL_ID
    assert "hydrogen" not in call_id


@pytest.mark.asyncio
async def test_explicit_model_keeps_the_provider_call_id(world):
    gateway, _, _ = world
    first = await ask(gateway, [USER], model="opus")
    assert first["choices"][0]["message"]["tool_calls"][0]["id"] == CALL_ID


# ---- Mức độ cho từng request và so sánh các mức ----


@pytest.mark.asyncio
async def test_playground_level_overrides_policy_and_router_mode(world):
    gateway, fake, _ = world
    gateway.smart_router.client.mode = "dam_bao"
    await gateway.route(CALLER.model_copy(update={"routing_mode": "sieu_tiet_kiem"}), [USER], None)
    await gateway.route(CALLER, [USER], None)
    assert [call["mode"] for call in fake.route_calls] == ["sieu_tiet_kiem", "dam_bao"]


@pytest.mark.asyncio
async def test_compare_levels_never_calls_a_model(world):
    gateway, fake, upstream = world
    result = await gateway.compare_levels(CALLER, [USER], options=OPTIONS)
    assert [item["level"] for item in result] == ["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"]
    assert {item["model"] for item in result} == {"hydrogen"}
    assert all(item["source"] == "irt_router" and item["estimated_cost_usd"] for item in result)
    assert upstream.executed == [] and len(fake.route_calls) == 5


@pytest.mark.asyncio
async def test_compare_levels_needs_the_irt_router(world):
    gateway, _, _ = world
    gateway.smart_router = None
    with pytest.raises(RoutingError) as error:
        await gateway.compare_levels(CallerContext(application_id="app_1", source="dashboard"), [USER])
    assert error.value.status == 409
