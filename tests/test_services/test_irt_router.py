"""Router IRT v3: bộ chọn model cho request model="auto" (thay Jev).

Kiểm: dùng đúng model router chọn và chuỗi dự phòng của router, chỉ chọn trong các provider irt_*
(model cũ không bao giờ được chọn), gửi candidates và chế độ, router lỗi, model mới tự xuất hiện,
Gateway chạy model kế tiếp khi model trước lỗi, và provider gọi thẳng hãng chỉ nhận đúng key của hãng.
Router được giả lập bằng httpx.MockTransport: không gọi mạng, không gọi API trả tiền.
"""

from __future__ import annotations

import asyncio
import json
import time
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
from src.services.litellm_provider import (
    ANTHROPIC_ENDPOINT,
    DASHSCOPE_ENDPOINT,
    DEEPSEEK_ENDPOINT,
    official_vendor,
)
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.policy_store import PolicyStore
from src.services.prompt_routing import ProviderCallError
from src.services.smart_routing import (
    DynamicModelRegistry,
    IrtRouter,
    IrtRouterClient,
    NoEligibleModelError,
    SmartRoutingObjective,
)
from src.services.smart_routing.irt_router import IrtRouterError

ORDER = [
    "chat-claude-haiku-5-5", "qwen-flash", "gemini-3.1-flash-lite", "gpt-5.6-luna", "deepseek-v4-flash",
    "chat-gemini-4-hydrogen", "chat-gpt-6.2-sol", "chat-claude-sonnet-5-5", "chat-gemini-4-neon",
    "chat-claude-opus-5-5", "chat-gemini-4-carbon", "chat-gpt-6.2-astra",
]
API = {m: m.removeprefix("chat-") for m in ORDER}
NAME = {api: name for name, api in API.items()}
NOW = datetime.now(UTC)


def _health(order=ORDER, disabled=()) -> dict:
    """Đúng dạng GET /health của irt-router v3."""
    return {"status": "ok", "selection_rule": "lambda", "order_cheap_to_expensive": list(order),
            "disabled_models": list(disabled)}


def _models(order=ORDER, api=API, enabled_off=()) -> dict:
    """Đúng dạng GET /models của irt-router v3."""
    return {"registry_version": "test", "models": [
        {"name": m, "api_model": api.get(m), "enabled": m not in enabled_off} for m in order
    ]}


def _model(mid: str, provider: str, name: str, pin: str, pout: str) -> Model:
    return Model(
        id=mid, provider_id=provider, model_name=name, display_name=name, enabled=True,
        context_limit=128_000, capabilities={"chat": True, "text": True, "max_output_tokens": 8192},
        prices=[ModelPrice(price_in=Decimal(pin), price_out=Decimal(pout), effective_from=NOW)],
        created_at=NOW, verified_at=NOW,
    )


def _provider(pid: str, base_url: str, secret: str) -> Provider:
    return Provider(id=pid, name=pid, base_url=base_url, secret_ref=secret, kind="external", status="active",
                    created_at=NOW, verified_at=NOW)


def _store() -> PolicyStore:
    store = PolicyStore()
    store.providers["irt_anthropic"] = _provider("irt_anthropic", ANTHROPIC_ENDPOINT, "ANTHROPIC_API_KEY")
    store.providers["irt_google"] = _provider(
        "irt_google", "https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY")
    store.providers["prov_openai"] = _provider("prov_openai", "https://api.openai.com/v1", "OPENAI_API_KEY")
    store.models["haiku"] = _model("haiku", "irt_anthropic", "claude-haiku-5-5", "0.10", "0.50")
    store.models["hydrogen"] = _model("hydrogen", "irt_google", "gemini-4-hydrogen", "1.5", "7.5")
    store.models["opus"] = _model("opus", "irt_anthropic", "claude-opus-5-5", "4", "20")
    # Model cũ, rất rẻ: không bao giờ được chọn vì không thuộc provider của router.
    store.models["oa-nano"] = _model("oa-nano", "prov_openai", "gpt-5-nano", "0.01", "0.02")
    return store


class FakeRouter:
    """Dịch vụ router v3 giả: /health, /models, /route (chọn trong candidates)."""

    def __init__(self, pick: str = "gemini-4-hydrogen", chain: tuple[str, ...] = ("claude-opus-5-5", "claude-haiku-5-5")):
        self.health = _health()
        self.models = _models()
        self.pick = pick
        self.chain = chain
        self.fail: str | None = None
        self.route_calls: list[dict] = []
        self.latency_calls: list[dict] = []
        self.fail_latency = False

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
        if request.url.path == "/latency":
            if self.fail_latency:
                return httpx.Response(500)
            self.latency_calls.append(body)
            return httpx.Response(200, json={"status": "ok"})
        self.route_calls.append(body)
        allowed = {NAME.get(a, a) for a in body.get("candidates", [])}
        pick = NAME.get(self.pick, self.pick)
        chain = [NAME.get(c, c) for c in self.chain if NAME.get(c, c) in allowed]
        probs = {n: 0.5 + 0.01 * i for i, n in enumerate(ORDER) if n in allowed}
        probs[pick] = 0.93
        return httpx.Response(200, json={
            "model": pick, "api_model": API.get(pick, pick), "mode": body.get("mode", "can_bang"),
            "tau": body.get("tau"), "P": probs, "fallback_chain": [pick, *chain], "fallback": False,
            "reason": "lambda rule",
        })

    def client(self, *, mode: str | None = None, ttl: float = 60.0) -> IrtRouterClient:
        return IrtRouterClient("http://router.test", mode=mode, catalog_ttl_s=ttl,
                               transport=httpx.MockTransport(self.handler))


async def _route(router: IrtRouter, text: str = "Giải phương trình x^2 = 4", **kw):
    return await router.route(
        request_id="req_1", application_id="app_1",
        messages=[ChatMessage(role="system", content="sys"), ChatMessage(role="user", content=text)],
        objective=kw.pop("objective", SmartRoutingObjective(strategy="balanced")), **kw,
    )


@pytest.mark.asyncio
async def test_uses_router_choice_and_its_fallback_chain():
    fake = FakeRouter()
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "hydrogen"
    assert d.selected_provider == "irt_google"
    assert d.decision.source == "irt_router"
    assert d.decision.selection_probability == pytest.approx(0.93)
    assert d.fallback_models == ("opus", "haiku")
    assert d.strategy == "irt_router_v3:can_bang"
    body = fake.route_calls[-1]
    assert sorted(body["candidates"]) == ["claude-haiku-5-5", "claude-opus-5-5", "gemini-4-hydrogen"]
    assert body["mode"] == "can_bang"
    assert "tau" not in body  # không đặt τ: router dùng quy tắc lambda


@pytest.mark.asyncio
async def test_only_eligible_model_bypasses_all_router_calls():
    def unexpected(request):
        pytest.fail(f"Unexpected IRT request to {request.url.path}")

    client = IrtRouterClient("http://router.test", transport=httpx.MockTransport(unexpected))
    try:
        decision = await _route(
            IrtRouter(DynamicModelRegistry(_store()), client),
            available_model_ids={"hydrogen", "opus"},
            blocked_model_ids={"opus"},
        )
    finally:
        await client.aclose()
    assert decision.selected_model == "hydrogen"
    assert decision.decision.source == "single_candidate"
    assert decision.decision.selection_probability is None
    assert decision.fallback_models == ()


@pytest.mark.asyncio
async def test_only_one_model_after_irt_catalog_filter_bypasses_inference():
    fake = FakeRouter()
    fake.health = _health(order=(NAME["gemini-4-hydrogen"],))
    decision = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert decision.selected_model == "hydrogen"
    assert decision.decision.source == "single_candidate"
    assert fake.route_calls == []


@pytest.mark.asyncio
async def test_catalog_and_inference_share_deadline():
    fake = FakeRouter()
    posted_deadlines = []
    health_finished_ms = []

    async def handler(request):
        if request.url.path == "/health":
            await asyncio.sleep(0.05)
            health_finished_ms.append(time.time_ns() // 1_000_000)
        elif request.url.path == "/route":
            posted_deadlines.append(int(request.headers["x-irt-deadline-unix-ms"]))
            await asyncio.sleep(0.2)
        return fake.handler(request)

    client = IrtRouterClient("http://router.test", timeout_s=0.15, transport=httpx.MockTransport(handler))
    try:
        decision = await _route(IrtRouter(DynamicModelRegistry(_store()), client, default_model="hydrogen"))
    finally:
        await client.aclose()
    assert len(posted_deadlines) == 1
    assert 0 < posted_deadlines[0] - health_finished_ms[0] < 125
    assert decision.decision.source == "deterministic_fallback"
    assert decision.selected_model == "hydrogen"
    assert any("IRT_DEADLINE_EXCEEDED" in reason for reason in decision.decision_reasons)


@pytest.mark.asyncio
async def test_catalog_exhausts_budget_before_inference():
    calls = []

    async def slow_catalog(request):
        calls.append(request.url.path)
        await asyncio.sleep(1)
        pytest.fail("The shared deadline did not cancel the catalog lookup")

    client = IrtRouterClient("http://router.test", timeout_s=0.03, transport=httpx.MockTransport(slow_catalog))
    try:
        decision = await _route(IrtRouter(DynamicModelRegistry(_store()), client))
    finally:
        await client.aclose()
    assert calls == ["/health"]
    assert decision.decision.source == "deterministic_fallback"
    assert any("IRT_DEADLINE_EXCEEDED" in reason for reason in decision.decision_reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize(("strategy", "mode"), [
    ("cost_optimized", "tiet_kiem"), ("quality_optimized", "dam_bao"), ("balanced", "can_bang"),
])
async def test_mode_follows_policy_strategy(strategy, mode):
    fake = FakeRouter()
    await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()),
                 objective=SmartRoutingObjective(strategy=strategy))
    assert fake.route_calls[-1]["mode"] == mode


@pytest.mark.asyncio
async def test_router_mode_setting_overrides_policy_strategy():
    fake = FakeRouter()
    await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client(mode="dam_bao_cao")),
                 objective=SmartRoutingObjective(strategy="cost_optimized"))
    assert fake.route_calls[-1]["mode"] == "dam_bao_cao"


@pytest.mark.asyncio
async def test_policy_tau_is_sent_to_router():
    fake = FakeRouter()
    await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()),
                 objective=SmartRoutingObjective(min_selection_probability=0.95))
    assert fake.route_calls[-1]["tau"] == 0.95


@pytest.mark.asyncio
async def test_old_models_are_never_candidates():
    fake = FakeRouter(pick="claude-haiku-5-5", chain=())
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert d.selected_model == "haiku"
    assert "oa-nano" not in (d.selected_model, *d.fallback_models, *d.decision.eligible_models)
    assert any(e.model_id == "oa-nano" and e.reason == "not_in_router_model_list" for e in d.excluded_models)
    assert "gpt-5-nano" not in fake.route_calls[-1]["candidates"]


@pytest.mark.asyncio
async def test_only_old_models_left_raises_no_eligible():
    store = _store()
    for mid in ("haiku", "hydrogen", "opus"):
        store.models[mid] = store.models[mid].model_copy(update={"enabled": False})
    with pytest.raises(NoEligibleModelError):
        await _route(IrtRouter(DynamicModelRegistry(store), FakeRouter().client()))


@pytest.mark.asyncio
async def test_blocked_model_is_not_sent_to_router():
    fake = FakeRouter(pick="claude-opus-5-5", chain=("claude-haiku-5-5",))
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()), blocked_model_ids={"hydrogen"})
    assert "gemini-4-hydrogen" not in fake.route_calls[-1]["candidates"]
    assert d.selected_model == "opus"
    assert "hydrogen" not in d.fallback_models


@pytest.mark.asyncio
async def test_router_picking_model_outside_candidates_falls_back():
    fake = FakeRouter(pick="gpt-6.2-astra")  # không có trong catalog
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client(), default_model="gemini-4-hydrogen"))
    assert d.status == "fallback"
    assert d.selected_model == "hydrogen"


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", ["500", "timeout"])
async def test_router_failure_uses_default_then_other_router_models(fail):
    fake = FakeRouter()
    fake.fail = fail
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client(), default_model="gemini-4-hydrogen")
    d = await _route(router)
    assert d.selected_model == "hydrogen"
    assert d.status == "fallback"
    assert d.decision.source == "deterministic_fallback"
    assert set(d.fallback_models) == {"haiku", "opus"}  # không có model cũ
    assert any("IRT router unavailable" in r for r in d.decision_reasons)


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["IRT_OVERLOADED", "IRT_DEADLINE_EXCEEDED", "unrecognized"])
async def test_router_503_reports_known_inference_failure(code):
    def reject(request):
        return httpx.Response(503, json={"detail": {"code": code}})

    client = IrtRouterClient("http://irt.test", transport=httpx.MockTransport(reject))
    try:
        expected = code if code != "unrecognized" else "HTTP 503"
        with pytest.raises(IrtRouterError, match=f"^{expected}$"):
            await client.decide([{"role": "user", "content": "Example"}], ["qwen-flash"])
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_router_list_cached_when_health_temporarily_fails():
    fake = FakeRouter(pick="claude-haiku-5-5", chain=())
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client(ttl=0))
    assert (await _route(router)).selected_model == "haiku"
    fake.health = {"broken": True}
    d = await _route(router)
    assert d.selected_model == "haiku"
    assert d.decision.source == "irt_router"


@pytest.mark.asyncio
async def test_new_model_appears_without_restart():
    store = _store()
    fake = FakeRouter()
    router = IrtRouter(DynamicModelRegistry(store), fake.client(ttl=0))
    assert (await _route(router)).selected_model == "hydrogen"

    # Chỉ catalog có model mới -> router chưa biết -> không gửi, không chọn.
    store.models["new"] = _model("new", "irt_google", "new-model-x", "0.2", "1.0")
    d = await _route(router)
    assert "new-model-x" not in fake.route_calls[-1]["candidates"]
    assert any(e.model_id == "new" and e.reason == "unknown_to_router" for e in d.excluded_models)

    # Router đăng ký model mới -> được gửi và chọn ngay, không khởi động lại.
    order = [*ORDER[:5], "new-model-x", *ORDER[5:]]
    fake.health = _health(order)
    fake.models = _models(order, {**API, "new-model-x": "new-model-x"})
    fake.pick = "new-model-x"
    assert (await _route(router)).selected_model == "new"


@pytest.mark.asyncio
async def test_router_disabled_models_are_not_candidates():
    fake = FakeRouter(pick="claude-opus-5-5", chain=())
    fake.health = _health(disabled=["chat-claude-haiku-5-5"])
    fake.models = _models(enabled_off=["chat-gemini-4-hydrogen"])
    d = await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()))
    assert fake.route_calls == []
    assert d.decision.source == "single_candidate"
    assert d.selected_model == "opus"
    reasons = {e.model_id: e.reason for e in d.excluded_models}
    assert reasons["haiku"] == reasons["hydrogen"] == "unknown_to_router"


@pytest.mark.asyncio
async def test_router_receives_redacted_conversation_and_tools():
    fake = FakeRouter()
    tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
    await _route(IrtRouter(DynamicModelRegistry(_store()), fake.client()),
                 text="Email tôi là nguyen.van.a@example.com, tóm tắt giúp", tools=tools)
    body = fake.route_calls[-1]
    assert body["tools"] == tools
    assert "nguyen.van.a@example.com" not in json.dumps(body, ensure_ascii=False)
    assert body["messages"][0] == {"role": "system", "content": "sys"}


def test_direct_vendor_binding_is_only_for_its_own_key():
    assert official_vendor(ANTHROPIC_ENDPOINT, "ANTHROPIC_API_KEY", "claude-haiku-5-5") == "anthropic"
    assert official_vendor(DEEPSEEK_ENDPOINT, "DEEPSEEK_API_KEY", "deepseek-v4-flash") == "deepseek"
    assert official_vendor(DASHSCOPE_ENDPOINT, "DASHSCOPE_API_KEY", "qwen-flash") == "alibaba"
    assert official_vendor(ANTHROPIC_ENDPOINT, "OPENAI_API_KEY", "claude-haiku-5-5") is None
    assert official_vendor("https://evil.example/v1", "ANTHROPIC_API_KEY", "claude-haiku-5-5") is None
    assert official_vendor(ANTHROPIC_ENDPOINT, "ANTHROPIC_API_KEY", "../escape") is None


def _gateway(
    router: IrtRouter, failing: set[str], executed: list[str], *, objective: SmartRoutingObjective | None = None,
) -> Gateway:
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
            ModelCandidate("haiku", "irt_anthropic", True, 100, 500),
            ModelCandidate("hydrogen", "irt_google", True, 1500, 7500),
            ModelCandidate("opus", "irt_anthropic", True, 4000, 20000),
            ModelCandidate("oa-nano", "prov_openai", True, 10, 20),
        ),
        routes={"easy": ("opus",), "medium": ("opus",), "hard": ("opus",)},
        uncertain_difficulty="medium", max_latency_ms=20000, max_cost_units=10_000_000,
        allow_external_egress=True,
    )
    provider = FakeProvider()
    providers = {"irt_anthropic": provider, "irt_google": provider, "prov_openai": provider}
    pricing = VersionedPricing(())

    class TestGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            return RequestRouting(policy=policy, providers=providers, pricing=pricing,
                                  smart_routing=objective or SmartRoutingObjective(strategy="balanced"))

    return TestGateway(policies={"app_1": policy}, providers=providers, traces=InMemoryTraceStore(),
                       pricing=pricing, smart_router=router)


CALLER = CallerContext(user_id="admin-1", role="platform_admin", application_id="app_1", source="dashboard")


@pytest.mark.asyncio
async def test_gateway_auto_request_executes_router_choice():
    fake = FakeRouter()
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), set(), executed)
    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    assert executed == ["hydrogen"]
    assert resp["model"] == "hydrogen"
    assert resp["gateway_metadata"]["routing_decision"]["decision"]["source"] == "irt_router"
    assert not resp["gateway_metadata"]["fallback_used"]


@pytest.mark.asyncio
async def test_gateway_auto_request_executes_the_only_model_in_policy():
    def unexpected(request):
        pytest.fail(f"Unexpected IRT request to {request.url.path}")

    client = IrtRouterClient("http://router.test", transport=httpx.MockTransport(unexpected))
    executed: list[str] = []
    gw = _gateway(
        IrtRouter(DynamicModelRegistry(_store()), client), set(), executed,
        objective=SmartRoutingObjective(strategy="balanced", allowed_model_ids=("opus",)),
    )
    try:
        resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    finally:
        await client.aclose()
    assert executed == ["opus"]
    assert resp["model"] == "opus"
    assert resp["gateway_metadata"]["routing_decision"]["decision"]["source"] == "single_candidate"
    assert not resp["gateway_metadata"]["fallback_used"]


@pytest.mark.asyncio
async def test_gateway_runs_next_model_of_router_chain_on_error():
    fake = FakeRouter()
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), {"hydrogen", "opus"}, executed)
    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    assert executed == ["hydrogen", "opus", "haiku"]
    assert resp["model"] == "haiku"
    assert resp["gateway_metadata"]["fallback_used"]
    assert len(fake.route_calls) == 1  # không gọi lại router


@pytest.mark.asyncio
async def test_explicit_model_bypasses_router():
    fake = FakeRouter()
    executed: list[str] = []
    gw = _gateway(IrtRouter(DynamicModelRegistry(_store()), fake.client()), set(), executed)
    await gw.route(CALLER, [ChatMessage(role="user", content="hi")], temperature=0.2, model="opus")
    assert executed == ["opus"]
    assert fake.route_calls == []


@pytest.mark.asyncio
async def test_policy_fallback_priority_only_reorders_eligible_models():
    router = IrtRouter(DynamicModelRegistry(_store()), FakeRouter().client())
    objective = SmartRoutingObjective(strategy="balanced", explicit_fallback_models=("oa-nano", "haiku"))
    decision = await _route(router, objective=objective)
    assert decision.selected_model == "hydrogen"
    assert decision.fallback_models == ("haiku", "opus")

    decision = await _route(router, objective=objective, blocked_model_ids=("haiku",))
    assert decision.selected_model == "hydrogen"
    assert decision.fallback_models == ("opus",)


@pytest.mark.asyncio
async def test_router_failure_logs_warning_with_request_id(caplog):
    fake = FakeRouter()
    fake.fail = "timeout"
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client(), default_model="opus")
    with caplog.at_level("WARNING", logger="src.services.smart_routing.irt_router"):
        decision = await _route(router)
    assert decision.decision.source == "deterministic_fallback"
    assert any("req_1" in rec.message and "IRT router unavailable" in rec.message for rec in caplog.records)


@pytest.mark.asyncio
async def test_metadata_resolver_logs_warning_on_openrouter_failure(caplog, monkeypatch):
    import httpx

    from src.services.smart_routing.metadata_resolver import ModelMetadataResolver

    class _BoomClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, *args, **kwargs):
            raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "AsyncClient", _BoomClient)
    resolver = ModelMetadataResolver()
    with caplog.at_level("WARNING", logger="src.services.smart_routing.metadata_resolver"):
        result = await resolver.fetch_openrouter_model("openai/gpt-5.4")
    assert result is None
    assert any("Failed to fetch OpenRouter metadata" in rec.message for rec in caplog.records)


@pytest.mark.asyncio
async def test_cached_catalog_preserves_irt_chain_without_store_access():
    store = _store()
    catalog = [(store.providers[m.provider_id], m) for m in store.models.values()]
    router = IrtRouter(DynamicModelRegistry(PolicyStore()), FakeRouter().client())
    decision = await _route(router, catalog=catalog)
    assert decision.selected_model == "hydrogen"
    assert decision.fallback_models == ("opus", "haiku")


@pytest.mark.asyncio
async def test_gateway_reports_measured_latency_to_router():
    """Sau khi gọi model, Gateway báo thời gian đo được để router cập nhật ước tính."""
    fake = FakeRouter()
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client())
    gw = _gateway(router, set(), [])
    await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    await router.drain_latency_reports()
    assert len(fake.latency_calls) == 1
    sent = fake.latency_calls[0]
    assert sent["model"] == "gemini-4-hydrogen" and sent["latency_s"] > 0
    assert sent["out_tokens"] == 15 and sent["answer_chars"] == len("Answer from hydrogen")
    assert sent["timed_out"] is False


@pytest.mark.asyncio
async def test_failed_latency_report_does_not_affect_the_answer():
    fake = FakeRouter()
    fake.fail_latency = True
    router = IrtRouter(DynamicModelRegistry(_store()), fake.client())
    gw = _gateway(router, set(), [])
    resp = await gw.route(CALLER, [ChatMessage(role="user", content="Chứng minh định lý")], temperature=0.2)
    await router.drain_latency_reports()
    assert resp["model"] == "hydrogen"
