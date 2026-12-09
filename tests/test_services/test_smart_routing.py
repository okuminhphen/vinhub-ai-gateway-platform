"""Comprehensive automated tests for Dynamic Capability-aware Zero-shot Smart Routing (Jev).

Covers Sections 5-17, Section 20 (New Model Generalization Test), and Section 21.
All provider and Jev responses are deterministically mocked — no external network calls or secrets.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import httpx
import pytest

from src.models.f02 import CallerContext, ChatMessage
from src.models.observability import TokenUsage
from src.models.policy import Model, ModelPrice, Provider
from src.models.routing import ModelCandidate, ProviderCompletion
from src.models.routing import PolicySnapshot as LegacyRoutingSnapshot
from src.services.gateway import Gateway, RequestRouting
from src.services.observability import InMemoryTraceStore, VersionedPricing
from src.services.policy_store import PolicyStore
from src.services.smart_routing import (
    DynamicModelRegistry,
    JevClient,
    JevDecisionResult,
    ModelMetadataResolver,
    NoEligibleModelError,
    SmartRouter,
    SmartRoutingObjective,
    extract_request_metadata,
    filter_candidates,
    normalize_jev_response,
)


class MockJevClient:
    def __init__(self, handler):
        self.model = "jev-1.14.0"
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    async def decide(self, payload: dict[str, Any]) -> JevDecisionResult:
        self.calls.append(payload)
        return self._handler(payload)

    async def aclose(self) -> None:
        return None


def _seed_store_with_models() -> PolicyStore:
    store = PolicyStore()
    now = datetime.now(UTC)
    store.providers["prov_ext"] = Provider(
        id="prov_ext",
        name="OpenAI",
        base_url="https://api.openai.com/v1",
        secret_ref="OPENAI_API_KEY",
        kind="external",
        status="active",
        created_at=now,
        verified_at=now,
    )
    store.providers["prov_int"] = Provider(
        id="prov_int",
        name="Internal vLLM",
        base_url="https://vllm.internal.local/v1",
        secret_ref="INTERNAL_VLLM_KEY",
        kind="internal",
        status="active",
        created_at=now,
        verified_at=now,
    )

    store.models["m_a"] = Model(
        id="m_a",
        provider_id="prov_ext",
        model_name="gpt-4o-mini",
        display_name="GPT-4o mini",
        description="Fast low-cost model for extraction and tool use",
        enabled=True,
        context_limit=128_000,
        capabilities={
            "text": True,
            "vision": True,
            "function_calling": True,
            "structured_output": True,
            "reasoning": False,
            "max_output_tokens": 16_384,
        },
        prices=[ModelPrice(price_in=Decimal("0.15"), price_out=Decimal("0.60"), effective_from=now)],
        created_at=now,
        verified_at=now,
        metadata_source="verified_registry",
    )
    store.models["m_b"] = Model(
        id="m_b",
        provider_id="prov_ext",
        model_name="gpt-4o",
        display_name="GPT-4o",
        description="Flagship multimodal reasoning and debugging model",
        enabled=True,
        context_limit=128_000,
        capabilities={
            "text": True,
            "vision": True,
            "function_calling": True,
            "structured_output": True,
            "reasoning": True,
            "max_output_tokens": 16_384,
        },
        prices=[ModelPrice(price_in=Decimal("2.50"), price_out=Decimal("10.00"), effective_from=now)],
        created_at=now,
        verified_at=now,
        metadata_source="verified_registry",
    )
    store.models["m_c"] = Model(
        id="m_c",
        provider_id="prov_int",
        model_name="internal-llama-8b",
        display_name="Internal Llama 8B",
        description="Private internal text model",
        enabled=True,
        context_limit=8_192,
        capabilities={
            "text": True,
            "vision": False,
            "function_calling": False,
            "structured_output": False,
            "reasoning": False,
            "max_output_tokens": 2_048,
        },
        prices=[ModelPrice(price_in=Decimal("0.05"), price_out=Decimal("0.08"), effective_from=now)],
        created_at=now,
        verified_at=now,
        metadata_source="admin_override",
    )
    return store


def test_metadata_normalization_overrides_and_missing_values():
    resolver = ModelMetadataResolver()
    now = datetime.now(UTC)
    provider = Provider(
        id="p1", name="Custom", base_url="https://custom.local", secret_ref="SECRET_SHOULD_NOT_LEAK",
        kind="internal", status="active", created_at=now, verified_at=now,
    )

    # Known model with admin override taking precedence
    known = Model(
        id="m1", provider_id="p1", model_name="openai/gpt-4o-mini",
        display_name="Custom Mini Name", enabled=True, context_limit=64_000,
        capabilities={"vision": False}, prices=[], created_at=now,
    )
    profile = resolver.resolve_profile(known, provider)
    assert profile.display_name == "Custom Mini Name"
    assert profile.capabilities.context_window == 64_000  # admin override wins over 128k
    assert profile.capabilities.vision is False  # admin override wins over True
    assert profile.capabilities.function_calling is True  # inherited from verified registry
    assert profile.performance.average_latency_ms is None  # never fabricated
    assert profile.performance.quality_score is None  # never fabricated
    assert "SECRET_SHOULD_NOT_LEAK" not in profile.model_dump_json()

    # Unknown custom model -> capabilities explicitly None (not assumed capable!)
    unknown = Model(
        id="m2", provider_id="p1", model_name="acme/private-v1",
        enabled=True, context_limit=None, capabilities={}, prices=[], created_at=now,
    )
    u_profile = resolver.resolve_profile(unknown, provider)
    assert u_profile.capabilities.vision is None
    assert u_profile.capabilities.function_calling is None
    assert u_profile.capabilities.structured_output is None
    assert u_profile.pricing.input_per_million_tokens is None


def test_candidate_filtering_hard_constraints():
    store = _seed_store_with_models()
    registry = DynamicModelRegistry(store)
    profiles = registry.list_profiles(include_disabled=True)

    # 1. Tool calling + vision excludes m_c
    req = extract_request_metadata(
        request_id="req_1",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Look at this screenshot and call lookup_order")],
        tools=[{"type": "function", "function": {"name": "lookup_order"}}],
        has_images=True,
    )
    res = filter_candidates(profiles, req, SmartRoutingObjective())
    assert {p.model_id for p in res.eligible_models} == {"m_a", "m_b"}
    assert any(e.model_id == "m_c" and e.reason == "vision_not_supported" for e in res.excluded_models)

    # 2. Internal-only egress excludes external providers m_a & m_b
    req_text = extract_request_metadata(
        request_id="req_2", application_id="app_1", messages=[ChatMessage(role="user", content="Summarize policy")]
    )
    res_egress = filter_candidates(profiles, req_text, SmartRoutingObjective(), allow_external_egress=False)
    assert [p.model_id for p in res_egress.eligible_models] == ["m_c"]

    # 3. Tight budget excludes expensive flagship m_b
    res_budget = filter_candidates(
        profiles, req_text, SmartRoutingObjective(max_estimated_cost_usd=Decimal("0.001"))
    )
    assert "m_b" not in {p.model_id for p in res_budget.eligible_models}
    assert any(e.model_id == "m_b" and e.reason == "estimated_cost_exceeds_budget" for e in res_budget.excluded_models)

    # 4. Context window limit excludes m_c (8k context)
    huge_req = extract_request_metadata(
        request_id="req_3", application_id="app_1",
        messages=[ChatMessage(role="user", content="word " * 10_000)],
    )
    res_ctx = filter_candidates(profiles, huge_req, SmartRoutingObjective())
    assert any(e.model_id == "m_c" and e.reason == "context_window_exceeded" for e in res_ctx.excluded_models)


def test_jev_response_normalization_typesafe_and_openrouter():
    ts = normalize_jev_response({
        "model": "jev-1.14.0",
        "answers": {
            "selected_model": {
                "type": "choice",
                "choice": "m_a",
                "probabilities": {"m_a": 0.82, "m_b": 0.18},
                "confidence": 0.85,
            }
        },
        "usage": {"input_tokens": 120, "output_tokens": 12},
    })
    assert ts.status == "success"
    assert ts.selected_model == "m_a"
    assert ts.selection_probability == 0.82

    or_resp = normalize_jev_response({
        "model": "typesafe/jev-1.14",
        "answers": {
            "selected_model": {
                "type": "choice",
                "selected": "m_b",
                "probabilities": {"m_a": 0.25, "m_b": 0.75},
                "confidence": 0.80,
            }
        },
        "usage": {"prompt_tokens": 90, "completion_tokens": 0, "cost": 0.00001},
    })
    assert or_resp.status == "success"
    assert or_resp.selected_model == "m_b"
    assert or_resp.routing_cost_usd == Decimal("0.00001")

    invalid = normalize_jev_response({"unexpected": True})
    assert invalid.status == "invalid_response"


@pytest.mark.asyncio
async def test_jev_client_timeout_and_http_handling():
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as hc:
        client = JevClient(api_key="test-secret-key", max_retries=1, timeout_ms=500, http_client=hc)
        res = await client.decide({"model": "jev-1.14.0", "state": {}, "questions": {}})
        assert res.status == "timeout"
        assert "test-secret-key" not in (res.error or "")


@pytest.mark.asyncio
async def test_single_candidate_bypass_and_no_eligible_error():
    store = _seed_store_with_models()
    registry = DynamicModelRegistry(store)
    jev = MockJevClient(lambda p: JevDecisionResult(selected_model="m_a", selection_probability=0.9, candidate_probabilities={"m_a": 0.9}))
    router = SmartRouter(registry, jev_client=jev)

    # Single eligible candidate (internal only -> m_c) MUST bypass Jev
    decision = await router.route(
        request_id="req_single",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Hello")],
        objective=SmartRoutingObjective(),
        allow_external_egress=False,
    )
    assert decision.selected_model == "m_c"
    assert decision.decision.source == "single_candidate"
    assert len(jev.calls) == 0

    # No eligible models -> raises NoEligibleModelError
    with pytest.raises(NoEligibleModelError) as exc:
        await router.route(
            request_id="req_none",
            application_id="app_1",
            messages=[ChatMessage(role="user", content="Need audio")],
            objective=SmartRoutingObjective(),
            has_audio=True,
        )
    assert len(exc.value.excluded_models) == 3
    assert {(e.model_id, e.reason) for e in exc.value.excluded_models} == {
        ("m_a", "audio_not_supported"), ("m_b", "audio_not_supported"), ("m_c", "audio_not_supported"),
    }


@pytest.mark.asyncio
async def test_invalid_jev_choice_and_low_probability_fallback():
    store = _seed_store_with_models()
    registry = DynamicModelRegistry(store)

    # Jev tries to select an unknown/excluded model -> rejected by validator -> deterministic policy fallback
    bad_jev = MockJevClient(lambda p: JevDecisionResult(
        selected_model="m_hallucinated",
        selection_probability=0.99,
        candidate_probabilities={"m_hallucinated": 0.99},
    ))
    router = SmartRouter(registry, jev_client=bad_jev)
    dec = await router.route(
        request_id="req_bad",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Analyze SQL deadlock")],
        objective=SmartRoutingObjective(strategy="cost_optimized", explicit_fallback_models=("m_a",)),
    )
    assert dec.decision.source == "deterministic_fallback"
    assert dec.selected_model in {"m_a", "m_b", "m_c"}
    assert "m_hallucinated" != dec.selected_model

    # Low selection probability triggers fallback
    low_prob_jev = MockJevClient(lambda p: JevDecisionResult(
        selected_model="m_b",
        selection_probability=0.35,
        candidate_probabilities={"m_b": 0.35, "m_a": 0.33, "m_c": 0.32},
    ))
    router2 = SmartRouter(registry, jev_client=low_prob_jev)
    dec2 = await router2.route(
        request_id="req_low",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Write a query")],
        objective=SmartRoutingObjective(min_selection_probability=0.60),
    )
    assert dec2.decision.source == "deterministic_fallback"
    assert any("jev_low_selection_probability" in r for r in dec2.decision_reasons)


@pytest.mark.asyncio
async def test_section_20_new_model_generalization_without_code_changes():
    """Section 20 Acceptance Test:
    1. Start with Models A, B, C.
    2. Submit request -> Jev sees {m_a, m_b, m_c}.
    3. Register & enable unseen Model D with capability profile (zero code changes).
    4. Submit request -> Model D dynamically appears in eligible candidates & Jev criteria and is selected.
    5. Disable Model D -> verify Model D is immediately excluded.
    """
    store = _seed_store_with_models()
    registry = DynamicModelRegistry(store)

    def jev_prefers_d_if_present(payload: dict[str, Any]) -> JevDecisionResult:
        choices = list(payload["questions"]["selected_model"]["criteria"].keys())
        if "m_d" in choices:
            probs = {c: (0.85 if c == "m_d" else round(0.15 / max(1, len(choices) - 1), 4)) for c in choices}
            return JevDecisionResult(selected_model="m_d", selection_probability=0.85, candidate_probabilities=probs)
        probs = {c: (0.80 if c == "m_b" else 0.10) for c in choices}
        return JevDecisionResult(selected_model="m_b", selection_probability=0.80, candidate_probabilities=probs)

    jev = MockJevClient(jev_prefers_d_if_present)
    router = SmartRouter(registry, jev_client=jev)
    objective = SmartRoutingObjective(strategy="quality_optimized")

    # Step 1 & 2: Only A, B, C exist
    d1 = await router.route(
        request_id="req_gen_1",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Optimize distributed PostgreSQL deadlock")],
        objective=objective,
    )
    assert set(d1.decision.eligible_models) == {"m_a", "m_b", "m_c"}
    assert d1.selected_model == "m_b"

    # Step 3 & 4: Register & enable unseen Model D dynamically in catalog
    now = datetime.now(UTC)
    store.models["m_d"] = Model(
        id="m_d",
        provider_id="prov_ext",
        model_name="claude-3-5-sonnet-20241022",
        display_name="Claude 3.5 Sonnet",
        description="Strong software engineering and SQL concurrency analysis",
        enabled=True,
        context_limit=200_000,
        capabilities={"text": True, "vision": True, "function_calling": True, "structured_output": True, "reasoning": True},
        prices=[ModelPrice(price_in=Decimal("1.50"), price_out=Decimal("6.00"), effective_from=now)],
        created_at=now,
        verified_at=now,
        metadata_source="verified_registry",
    )

    # Step 5, 6, 7: Submit same request -> Model D appears dynamically in Jev choices and is selected!
    d2 = await router.route(
        request_id="req_gen_2",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Optimize distributed PostgreSQL deadlock")],
        objective=objective,
    )
    assert "m_d" in d2.decision.eligible_models
    assert "m_d" in jev.calls[-1]["questions"]["selected_model"]["criteria"]
    assert d2.selected_model == "m_d"
    assert d2.decision.source == "jev"

    # Step 8 & 9: Disable Model D -> immediately excluded from candidates & Jev
    store.models["m_d"] = store.models["m_d"].model_copy(update={"enabled": False})
    d3 = await router.route(
        request_id="req_gen_3",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Optimize distributed PostgreSQL deadlock")],
        objective=objective,
    )
    assert "m_d" not in d3.decision.eligible_models
    assert any(e.model_id == "m_d" and e.reason == "model_disabled_or_unavailable" for e in d3.excluded_models)


@pytest.mark.asyncio
async def test_gateway_end_to_end_single_target_execution_and_trace():
    store = _seed_store_with_models()
    registry = DynamicModelRegistry(store)
    jev = MockJevClient(lambda p: JevDecisionResult(
        selected_model="m_a",
        selection_probability=0.88,
        candidate_probabilities={"m_a": 0.88, "m_b": 0.08, "m_c": 0.04},
        routing_latency_ms=42,
    ))
    smart_router = SmartRouter(registry, jev_client=jev)

    executed_models: list[str] = []

    class FakeProvider:
        async def invoke(self, model_id: str, payload) -> ProviderCompletion:
            executed_models.append(model_id)
            return ProviderCompletion(
                content=f"Answer from {model_id}",
                usage=TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                finish_reason="stop",
            )

    legacy_policy = LegacyRoutingSnapshot(
        app_id="app_1",
        version="policy_v1",
        models=(
            ModelCandidate("m_a", "prov_ext", True, 150, 600),
            ModelCandidate("m_b", "prov_ext", True, 2500, 10000),
            ModelCandidate("m_c", "prov_int", False, 50, 80),
        ),
        routes={"easy": ("m_a",), "medium": ("m_a",), "hard": ("m_b",)},
        uncertain_difficulty="medium",
        max_latency_ms=20000,
        max_cost_units=10_000_000,
        allow_external_egress=True,
    )
    traces = InMemoryTraceStore()
    pricing = VersionedPricing(())

    class SmartTestGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            return RequestRouting(
                policy=legacy_policy,
                providers={"prov_ext": FakeProvider(), "prov_int": FakeProvider()},
                pricing=pricing,
                smart_routing=SmartRoutingObjective(strategy="balanced"),
            )

    gw = SmartTestGateway(
        policies={"app_1": legacy_policy},
        providers={"prov_ext": FakeProvider(), "prov_int": FakeProvider()},
        traces=traces,
        pricing=pricing,
        smart_router=smart_router,
    )

    caller = CallerContext(user_id="admin-1", role="platform_admin", application_id="app_1", source="dashboard")
    resp = await gw.route(caller, [ChatMessage(role="user", content="Extract invoice date")], temperature=0.2)

    # Only ONE target LLM executed on happy path
    assert executed_models == ["m_a"]
    assert resp["model"] == "m_a"
    rd = resp["gateway_metadata"]["routing_decision"]
    assert rd is not None
    assert rd["selected_model"] == "m_a"
    assert rd["decision"]["source"] == "jev"
    assert rd["decision"]["selection_probability"] == 0.88
    assert rd["decision"]["measured_quality_score"] is None


# --- F01: che PII trước mọi lượt gửi sang Jev (mentor 07/12, P0) -------------------------

_PII_PROMPT = "nv Trần Thị Test, sdt 0912345678, cccd 001099012345"
_PII_VALUES = ("0912345678", "001099012345")


def _jev_picks_m_a() -> MockJevClient:
    return MockJevClient(lambda p: JevDecisionResult(
        selected_model="m_a",
        selection_probability=0.9,
        candidate_probabilities={"m_a": 0.9, "m_b": 0.06, "m_c": 0.04},
    ))


def _assert_no_pii(payload: dict[str, Any]) -> None:
    import json

    blob = json.dumps(payload, ensure_ascii=False)
    for value in _PII_VALUES:
        assert value not in blob


@pytest.mark.asyncio
async def test_jev_payload_masks_pii_in_user_message():
    jev = _jev_picks_m_a()
    router = SmartRouter(DynamicModelRegistry(_seed_store_with_models()), jev_client=jev)
    dec = await router.route(
        request_id="req_pii_user",
        application_id="app_1",
        messages=[ChatMessage(role="user", content=_PII_PROMPT)],
        objective=SmartRoutingObjective(),
    )
    assert dec.decision.source == "jev"
    assert len(jev.calls) == 1
    _assert_no_pii(jev.calls[0])
    import json

    blob = json.dumps(jev.calls[0], ensure_ascii=False)
    assert "[PHONE]" in blob or "[ID_NUMBER]" in blob


@pytest.mark.asyncio
async def test_jev_payload_masks_pii_in_system_and_assistant_messages():
    jev = _jev_picks_m_a()
    router = SmartRouter(DynamicModelRegistry(_seed_store_with_models()), jev_client=jev)
    await router.route(
        request_id="req_pii_roles",
        application_id="app_1",
        messages=[
            ChatMessage(role="system", content=f"Hồ sơ: {_PII_PROMPT}"),
            ChatMessage(role="assistant", content=f"Đã ghi nhận {_PII_PROMPT}"),
            ChatMessage(role="user", content="Tóm tắt giúp tôi"),
        ],
        objective=SmartRoutingObjective(),
    )
    assert len(jev.calls) == 1
    _assert_no_pii(jev.calls[0])


@pytest.mark.asyncio
async def test_jev_payload_masks_pii_straddling_truncation_limit():
    from src.services.smart_routing.decision_builder import MAX_PROMPT_CHARS_FOR_JEV

    jev = _jev_picks_m_a()
    router = SmartRouter(DynamicModelRegistry(_seed_store_with_models()), jev_client=jev)
    filler = "x" * (MAX_PROMPT_CHARS_FOR_JEV - 10)
    await router.route(
        request_id="req_pii_cut",
        application_id="app_1",
        messages=[ChatMessage(role="user", content=f"{filler} sdt 0912345678 cccd 001099012345")],
        objective=SmartRoutingObjective(),
    )
    assert len(jev.calls) == 1
    import json

    blob = json.dumps(jev.calls[0], ensure_ascii=False)
    for fragment in ("0912", "09123", "00109901"):
        assert fragment not in blob


@pytest.mark.asyncio
async def test_jev_payload_keeps_text_without_pii():
    jev = _jev_picks_m_a()
    router = SmartRouter(DynamicModelRegistry(_seed_store_with_models()), jev_client=jev)
    await router.route(
        request_id="req_no_pii",
        application_id="app_1",
        messages=[ChatMessage(role="user", content="Analyze SQL deadlock in orders table")],
        objective=SmartRoutingObjective(),
    )
    import json

    assert "Analyze SQL deadlock in orders table" in json.dumps(jev.calls[0], ensure_ascii=False)


@pytest.mark.asyncio
async def test_jev_skipped_fail_closed_when_redaction_unverifiable(monkeypatch):
    from src.services.smart_routing import decision_builder

    monkeypatch.setattr(decision_builder, "contains_pii", lambda _text: True)
    jev = _jev_picks_m_a()
    router = SmartRouter(DynamicModelRegistry(_seed_store_with_models()), jev_client=jev)
    dec = await router.route(
        request_id="req_fail_closed",
        application_id="app_1",
        messages=[ChatMessage(role="user", content=_PII_PROMPT)],
        objective=SmartRoutingObjective(),
    )
    assert jev.calls == []
    assert dec.decision.source == "deterministic_fallback"
    assert dec.decision.routing_cost_usd is None
    assert dec.routing_latency_ms == 0
    assert dec.selected_model in {"m_a", "m_b", "m_c"}
    assert any("không xác minh được bản che" in r for r in dec.decision_reasons)
    assert not any(v in " ".join(dec.decision_reasons) for v in _PII_VALUES)


@pytest.mark.asyncio
async def test_gateway_without_guardrail_masks_pii_before_jev_and_provider():
    store = _seed_store_with_models()
    jev = _jev_picks_m_a()
    smart_router = SmartRouter(DynamicModelRegistry(store), jev_client=jev)
    provider_payloads: list[Any] = []

    class FakeProvider:
        async def invoke(self, model_id: str, payload) -> ProviderCompletion:
            provider_payloads.append(payload)
            return ProviderCompletion(
                content="ok",
                usage=TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                finish_reason="stop",
            )

    policy = LegacyRoutingSnapshot(
        app_id="app_1",
        version="policy_v1",
        models=(
            ModelCandidate("m_a", "prov_ext", True, 150, 600),
            ModelCandidate("m_b", "prov_ext", True, 2500, 10000),
            ModelCandidate("m_c", "prov_int", False, 50, 80),
        ),
        routes={"easy": ("m_a",), "medium": ("m_a",), "hard": ("m_b",)},
        uncertain_difficulty="medium",
        max_latency_ms=20000,
        max_cost_units=10_000_000,
        allow_external_egress=True,
    )
    pricing = VersionedPricing(())

    class SmartTestGateway(Gateway):
        async def _resolve(self, caller, messages, at):
            return RequestRouting(
                policy=policy,
                providers={"prov_ext": FakeProvider(), "prov_int": FakeProvider()},
                pricing=pricing,
                smart_routing=SmartRoutingObjective(strategy="balanced"),
            )

    gw = SmartTestGateway(
        policies={"app_1": policy},
        providers={"prov_ext": FakeProvider(), "prov_int": FakeProvider()},
        traces=InMemoryTraceStore(),
        pricing=pricing,
        smart_router=smart_router,
    )
    caller = CallerContext(user_id="admin-1", role="platform_admin", application_id="app_1", source="dashboard")
    await gw.route(caller, [ChatMessage(role="user", content=_PII_PROMPT)], temperature=0.2)

    assert len(jev.calls) == 1
    _assert_no_pii(jev.calls[0])
    assert provider_payloads
    for payload in provider_payloads:
        assert not any(v in repr(payload) for v in _PII_VALUES)
