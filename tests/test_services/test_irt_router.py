"""Router IRT v1, bộ chọn model duy nhất (đã gỡ Jev).

Kiểm: chọn theo τ, chuỗi dự phòng theo đúng quy tắc τ, chỉ dùng danh sách model của router,
router lỗi, model mới tự xuất hiện, và Gateway chạy model kế tiếp khi model trước lỗi.
Router v1 được giả lập bằng httpx.MockTransport: không gọi mạng, không gọi API trả tiền.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest

from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import TokenUsage
from src.models.policy import Model, ModelPrice, Provider
from src.models.routing import ModelCandidate, ProviderCompletion
from src.models.routing import PolicySnapshot as LegacyRoutingSnapshot
from src.services.gateway import Gateway, RequestRouting
from src.services.litellm_provider import LLM_GATEWAY_ENDPOINT, official_vendor
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.policy_store import PolicyStore
from src.services.prompt_routing import ProviderCallError
from src.services.smart_routing import (
    DynamicModelRegistry,
    IrtRouter,
    IrtRouterClient,
    NoEligibleModelError,
    SmartRoutingObjective,
    chain_by_threshold,
)

ORDER = [
    "chat-claude-haiku-5-5", "qwen-flash", "gemini-3.1-flash-lite", "gpt-5.6-luna", "deepseek-v4-flash",
    "chat-gemini-4-hydrogen", "chat-gpt-6.2-sol", "chat-claude-sonnet-5-5", "chat-gemini-4-neon",
    "chat-claude-opus-5-5", "chat-gemini-4-carbon",
]
API = {m: (None if m == "chat-gemini-4-neon" else m.removeprefix("chat-")) for m in ORDER}


def _health(order=ORDER, disabled=()) -> dict:
    """Đúng dạng GET /health của irt-router."""
    return {"status": "ok", "order_cheap_to_expensive": list(order), "disabled_models": list(disabled)}


def _models(order=ORDER, api=API, enabled_off=()) -> dict:
    """Đúng dạng GET /models của irt-router."""
    return {"registry_version": "test", "models": [
        {"name": m, "api_model": api.get(m), "enabled": m not in enabled_off} for m in order
    ]}


def _probs(**over: float) -> dict[str, float]:
    """P theo tên router; tham số truyền theo tên API cho dễ đọc."""
    by_api = {api: name for name, api in API.items() if api}
    p = dict.fromkeys(ORDER, 0.5)
    p.update({by_api.get(k, k): v for k, v in over.items()})
    return p


NOW = datetime.now(UTC)


def _model(mid: str, provider: str, name: str, pin: str, pout: str) -> Model:
    return Model(
        id=mid, provider_id=provider, model_name=name, display_name=name, enabled=True,
        context_limit=128_000, capabilities={"chat": True, "text": True, "max_output_tokens": 8192},
        prices=[ModelPrice(price_in=Decimal(pin), price_out=Decimal(pout), effective_from=NOW)],
        created_at=NOW, verified_at=NOW,
    )


def _store() -> PolicyStore:
    store = PolicyStore()
    store.providers["llm_gateway"] = Provider(
        id="llm_gateway", name="LLM Gateway", base_url=LLM_GATEWAY_ENDPOINT, secret_ref="LLM_GATEWAY_API_KEY",
        kind="external", status="active", created_at=NOW, verified_at=NOW,
    )
    store.providers["prov_openai"] = Provider(
        id="prov_openai", name="OpenAI", base_url="https://api.openai.com/v1", secret_ref="OPENAI_API_KEY",
        kind="external", status="active", created_at=NOW, verified_at=NOW,
    )
    store.models["gw-haiku"] = _model("gw-haiku", "llm_gateway", "claude-haiku-5-5", "0.10", "0.50")
    store.models["gw-hydrogen"] = _model("gw-hydrogen", "llm_gateway", "gemini-4-hydrogen", "1.5", "7.5")
    store.models["gw-opus"] = _model("gw-opus", "llm_gateway", "claude-opus-5-5", "4", "20")
    # Model cũ, rất rẻ: không bao giờ được chọn vì không thuộc danh sách của router.
    store.models["oa-nano"] = _model("oa-nano", "prov_openai", "gpt-5-nano", "0.01", "0.02")
    return store


class FakeRouter:
    """Dịch vụ router v1 giả: /health và /route, có thể đổi danh sách model hoặc làm hỏng."""

    def __init__(self, probs: dict[str, float] | None = None):
        self.health = _health()
        self.models = _models()
        self.probs = probs or _probs()
        self.fail: str | None = None
        self.route_calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if self.fail == "500":
            return httpx.Response(500, json={"error": "boom"})
        if request.url.path == "/health":
            return httpx.Response(200, json=self.health)
        if request.url.path == "/models":
            return httpx.Response(200, json=self.models)
        body = json.loads(request.content)
        self.route_calls.append(body)
        return httpx.Response(200, json={
            "model": "x", "api_model": "x", "P": self.probs, "tau": body.get("tau", 0.9), "fallback": False,
        })

    def client(self, *, tau: float | None = 0.9, ttl: float = 60.0) -> IrtRouterClient:
        return IrtRouterClient("http://router.test", tau=tau, catalog_ttl_s=ttl,
                               transport=httpx.MockTransport(self.handler))


async def _route(router: IrtRouter, text: str = "Giải phương trình x^2 = 4", **kw):
    return await router.route(
        request_id="req_1", application_id="app_1",
        messages=[ChatMessage(role="system", content="sys"), ChatMessage(role="user", content=text)],
        objective=kw.pop("objective", SmartRoutingObjective(strategy="balanced")), **kw,
    )


def test_chain_reapplies_tau_rule_after_each_removal():
    order = ("a", "b", "c", "d")  # rẻ -> đắt
    probs = {"a": 0.95, "b": 0.50, "c": 0.92, "d": 0.97}
    # a: rẻ nhất đạt τ; bỏ a -> c rẻ nhất đạt; bỏ c -> d; chỉ còn b.
    assert chain_by_threshold(probs, 0.9, order) == ["a", "c", "d", "b"]
    # Không ai đạt τ: P cao nhất trước, hòa thì rẻ hơn.
    assert chain_by_threshold({"a": 0.6, "b": 0.8, "c": 0.8, "d": 0.7}, 0.9, order) == ["b", "c", "d", "a"]


@pytest.mark.asyncio
async def test_picks_cheapest_model_reaching_tau_and_orders_fallbacks_by_same_rule():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.70, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "gw-hydrogen"
    assert d.selected_provider == "llm_gateway"
    assert d.decision.source == "irt_router"
    assert d.decision.selection_probability == pytest.approx(0.93)
    # Bỏ hydrogen -> opus (rẻ nhất còn lại đạt τ) -> haiku.
    assert d.fallback_models == ("gw-opus", "gw-haiku")
    assert set(d.decision.candidate_probabilities) == {"gw-haiku", "gw-hydrogen", "gw-opus"}
    assert fake.route_calls == [{
        "model": "auto", "tau": 0.9,
        "messages": [{"role": "system", "content": "sys"}, {"role": "user", "content": "Giải phương trình x^2 = 4"}],
    }]


@pytest.mark.asyncio
async def test_old_models_are_never_candidates():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.95}))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "gw-haiku"
    assert "oa-nano" not in (d.selected_model, *d.fallback_models)
    assert "oa-nano" not in d.decision.eligible_models
    assert any(e.model_id == "oa-nano" and e.reason == "not_in_router_model_list" for e in d.excluded_models)


@pytest.mark.asyncio
async def test_only_old_models_left_raises_no_eligible():
    store = _store()
    for mid in ("gw-haiku", "gw-hydrogen", "gw-opus"):
        store.models[mid] = store.models[mid].model_copy(update={"enabled": False})
    with pytest.raises(NoEligibleModelError):
        await _route(IrtRouter(DynamicModelRegistry(store), FakeRouter().client()))


@pytest.mark.asyncio
async def test_no_model_reaches_tau_picks_highest_probability():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.60, "gemini-4-hydrogen": 0.85, "claude-opus-5-5": 0.80}))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "gw-hydrogen"
    assert d.fallback_models == ("gw-opus", "gw-haiku")
    assert any("No model reached tau" in r for r in d.decision_reasons)


@pytest.mark.asyncio
async def test_blocked_model_is_never_selected():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.60, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()), blocked_model_ids={"gw-hydrogen"})
    assert d.selected_model == "gw-opus"
    assert "gw-hydrogen" not in d.fallback_models


@pytest.mark.asyncio
async def test_policy_tau_overrides_global_tau():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.93, "gemini-4-hydrogen": 0.96, "claude-opus-5-5": 0.97}))
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client(tau=0.9))
    d = await _route(router, objective=SmartRoutingObjective(min_selection_probability=0.95))
    assert fake.route_calls[-1]["tau"] == 0.95
    assert d.selected_model == "gw-hydrogen"


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", ["500", "timeout"])
async def test_router_failure_uses_default_then_other_router_models(fail):
    fake = FakeRouter()
    fake.fail = fail
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client(), default_model="gemini-4-hydrogen")
    d = await _route(router)
    assert d.selected_model == "gw-hydrogen"
    assert d.status == "fallback"
    assert d.decision.source == "deterministic_fallback"
    assert set(d.fallback_models) == {"gw-haiku", "gw-opus"}  # không có model cũ
    assert any("IRT router unavailable" in r for r in d.decision_reasons)


@pytest.mark.asyncio
async def test_router_failure_without_default_still_uses_only_router_models():
    fake = FakeRouter()
    fake.fail = "500"
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client(), default_model="not-in-catalog"))
    assert {d.selected_model, *d.fallback_models} == {"gw-haiku", "gw-hydrogen", "gw-opus"}


@pytest.mark.asyncio
async def test_router_list_cached_when_health_temporarily_fails():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.95}))
    client = fake.client(ttl=0)  # luôn đọc lại /health
    router = IrtRouter(DynamicModelRegistry(_store()), client)
    assert (await _route(router)).selected_model == "gw-haiku"
    fake.health = {"broken": True}  # /health trả dữ liệu lạ: giữ danh sách cũ
    d = await _route(router)
    assert d.selected_model == "gw-haiku"
    assert d.decision.source == "irt_router"


@pytest.mark.asyncio
async def test_new_model_appears_without_restart():
    """Thêm model mới: router đăng ký θ (xuất hiện ở /health) + catalog thêm model cùng tên API."""
    store = _store()
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.70, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    router = IrtRouter(DynamicModelRegistry(store), fake.client(ttl=0))
    assert (await _route(router)).selected_model == "gw-hydrogen"

    # Bước 1: chỉ catalog có model mới -> router chưa biết -> không được chọn.
    store.models["gw-new"] = _model("gw-new", "llm_gateway", "new-model-x", "0.2", "1.0")
    d = await _route(router)
    assert d.selected_model == "gw-hydrogen"
    assert any(e.model_id == "gw-new" and e.reason == "unknown_to_router" for e in d.excluded_models)

    # Bước 2: router đăng ký model mới (rẻ hơn hydrogen, P đạt τ) -> được chọn ngay, không khởi động lại.
    order = [*ORDER[:5], "new-model-x", *ORDER[5:]]
    fake.health = _health(order)
    fake.models = _models(order, {**API, "new-model-x": "new-model-x"})
    fake.probs = {**fake.probs, "new-model-x": 0.94}
    d = await _route(router)
    assert d.selected_model == "gw-new"
    assert d.fallback_models[0] == "gw-hydrogen"

    # Bước 3: tắt model trong catalog -> biến mất khỏi ứng viên.
    store.models["gw-new"] = store.models["gw-new"].model_copy(update={"enabled": False})
    assert (await _route(router)).selected_model == "gw-hydrogen"


@pytest.mark.asyncio
async def test_router_disabled_models_are_not_candidates():
    """Model tắt ở router (disabled_models hoặc enabled=false trong /models) không được chọn."""
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.95, "gemini-4-hydrogen": 0.96, "claude-opus-5-5": 0.97}))
    fake.health = _health(disabled=["chat-claude-haiku-5-5"])
    fake.models = _models(enabled_off=["chat-gemini-4-hydrogen"])
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "gw-opus"
    assert d.fallback_models == ()
    reasons = {e.model_id: e.reason for e in d.excluded_models}
    assert reasons["gw-haiku"] == reasons["gw-hydrogen"] == "unknown_to_router"


@pytest.mark.asyncio
async def test_router_receives_redacted_conversation_and_tools():
    """Router nhận cả hội thoại đã che PII và tools, không nhận PII thô."""
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.95}))
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
    await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()),
                 text="Email tôi là nguyen.van.a@example.com, tóm tắt giúp", tools=tools)
    body = fake.route_calls[-1]
    assert body["tools"] == tools
    assert "nguyen.van.a@example.com" not in json.dumps(body, ensure_ascii=False)
    assert body["messages"][0] == {"role": "system", "content": "sys"}


@pytest.mark.asyncio
async def test_missing_models_endpoint_falls_back_without_crash():
    """Router cũ không có GET /models: coi như router không dùng được, dùng model mặc định."""
    fake = FakeRouter()
    original = fake.handler

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/models":
            return httpx.Response(404, json={"detail": "Not Found"})
        return original(request)

    client = IrtRouterClient("http://router.test", tau=0.9, transport=httpx.MockTransport(handler))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), client, default_model="gemini-4-hydrogen"))
    assert d.status == "fallback"
    assert d.selected_model == "gw-hydrogen"


def test_llm_gateway_binding_is_only_for_its_own_secret():
    assert official_vendor(LLM_GATEWAY_ENDPOINT, "LLM_GATEWAY_API_KEY", "claude-haiku-5-5") == "llm_gateway"
    assert official_vendor(LLM_GATEWAY_ENDPOINT, "OPENAI_API_KEY", "claude-haiku-5-5") is None
    assert official_vendor("https://evil.example/v1", "LLM_GATEWAY_API_KEY", "claude-haiku-5-5") is None
    assert official_vendor(LLM_GATEWAY_ENDPOINT, "LLM_GATEWAY_API_KEY", "../escape") is None


def _gateway(router: IrtRouter, failing: set[str], executed: list[str]) -> Gateway:
    class FakeProvider:
        async def invoke(self, model_id: str, payload) -> ProviderCompletion:
            executed.append(model_id)
            if model_id in failing:
                raise ProviderCallError("server_error", status_code=503)
            return ProviderCompletion(
                content=f"Answer from {model_id}",
                usage=TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                finish_reason="stop",
            )

    policy = LegacyRoutingSnapshot(
        app_id="app_1", version="policy_v1",
        models=(
            ModelCandidate("gw-haiku", "llm_gateway", True, 100, 500),
            ModelCandidate("gw-hydrogen", "llm_gateway", True, 1500, 7500),
            ModelCandidate("gw-opus", "llm_gateway", True, 4000, 20000),
            ModelCandidate("oa-nano", "prov_openai", True, 10, 20),
        ),
        routes={"easy": ("gw-opus",), "medium": ("gw-opus",), "hard": ("gw-opus",)},
        uncertain_difficulty="medium", max_latency_ms=20000, max_cost_units=10_000_000,
        allow_external_egress=True,
    )
    provider = FakeProvider()
    providers = {"llm_gateway": provider, "prov_openai": provider}
    pricing = VersionedPricing(())

    class TestGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            return RequestRouting(policy=policy, providers=providers, pricing=pricing,
                                  smart_routing=SmartRoutingObjective(strategy="balanced"))

    return TestGateway(policies={"app_1": policy}, providers=providers, traces=InMemoryTraceStore(),
                       pricing=pricing, smart_router=router)


CALLER = CallerContext(user_id="admin-1", role="platform_admin", application_id="app_1", source="dashboard")


@pytest.mark.asyncio
async def test_gateway_auto_request_executes_only_router_choice():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.70, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), set(), executed)

    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    assert executed == ["gw-hydrogen"]
    assert resp["model"] == "gw-hydrogen"
    assert resp["gateway_metadata"]["routing_decision"]["decision"]["source"] == "irt_router"
    assert not resp["gateway_metadata"]["fallback_used"]


@pytest.mark.asyncio
async def test_gateway_skips_failed_model_and_runs_next_by_tau_rule():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.70, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), {"gw-hydrogen"}, executed)

    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    assert executed == ["gw-hydrogen", "gw-opus"]
    assert resp["model"] == "gw-opus"
    assert resp["gateway_metadata"]["fallback_used"]
    assert len(fake.route_calls) == 1  # P không đổi: không gọi lại router


@pytest.mark.asyncio
async def test_gateway_tries_whole_chain_until_one_succeeds():
    fake = FakeRouter(_probs(**{"claude-haiku-5-5": 0.70, "gemini-4-hydrogen": 0.93, "claude-opus-5-5": 0.96}))
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), {"gw-hydrogen", "gw-opus"}, executed)

    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    assert executed == ["gw-hydrogen", "gw-opus", "gw-haiku"]
    assert resp["model"] == "gw-haiku"


@pytest.mark.asyncio
async def test_explicit_model_bypasses_router():
    fake = FakeRouter()
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), set(), executed)
    await gw.route(CALLER, [ChatMessage(role="user", content="hi")], temperature=0.2, model="gw-opus")
    assert executed == ["gw-opus"]
    assert fake.route_calls == []
