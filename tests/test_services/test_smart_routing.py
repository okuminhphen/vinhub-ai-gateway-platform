"""Tests for the hard-constraint layer used by the IRT router: metadata normalization and filtering.

Router selection itself is covered in test_irt_router.py. No external network calls or secrets.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from src.models.f02 import ChatMessage
from src.models.policy import Model, ModelPrice, Provider
from src.services.policy_store import PolicyStore
from src.services.smart_routing import (
    DynamicModelRegistry,
    ModelMetadataResolver,
    SmartRoutingObjective,
    extract_request_metadata,
    filter_candidates,
)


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
