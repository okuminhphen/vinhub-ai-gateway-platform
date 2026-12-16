"""Effective F01 input limits and request budget on the active Gateway."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import Mock

import pytest

from src.applications.playground import RoutingError
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import input_token_bound
from src.gateway.prompt_routing import RequestPII
from src.guardrail.engine import evaluate_app_input
from src.models.f02 import ChatMessage
from src.models.guardrail import GuardrailPolicySnapshot, PiiGuardrailConfig
from tests.fixtures.f01_input_limit import make_input_limit_runtime  # noqa: F401

APP_ID = "app_limits"


def test_active_routing_input_and_cost_defaults(monkeypatch):
    monkeypatch.delenv("F01_MAX_INPUT_TOKENS", raising=False)
    monkeypatch.delenv("F01_MAX_COST_USD", raising=False)

    config = ActiveRoutingSettings(_env_file=None)

    assert config.max_input_tokens == 32768
    assert config.max_cost_usd == Decimal("0.10")
    assert ActiveRoutingSettings(_env_file=None, max_input_tokens=131072).max_input_tokens == 131072
    with pytest.raises(ValueError, match="max_input_tokens"):
        ActiveRoutingSettings(_env_file=None, max_input_tokens=131073)


@pytest.mark.parametrize(("policy_limit", "effective"), [(4096, 4096), (16384, 8192), (None, 8192)])
def test_gateway_limits_plan_and_binding_to_smaller_policy_or_server_limit(input_limit_runtime, policy_limit, effective):
    record = input_limit_runtime.save_policy(APP_ID, limit=policy_limit)
    gateway = input_limit_runtime.gateway(ActiveRoutingSettings(_env_file=None, max_input_tokens=8192))
    at = datetime.now(UTC)

    plan = gateway.plan_snapshot(record, APP_ID, at)
    binding = plan.providers[input_limit_runtime.provider.id]._bindings[input_limit_runtime.model.id]
    assert binding.max_input_tokens == effective
    assert gateway.bind_snapshot(
        record, APP_ID, [ChatMessage(role="user", content="x" * (effective - 96))], at,
    ).policy.models
    with pytest.raises(RoutingError) as rejected:
        gateway.bind_snapshot(
            record, APP_ID, [ChatMessage(role="user", content="x" * (effective - 95))], at,
        )
    assert rejected.value.status == 400
    assert rejected.value.code == "INPUT_TOO_LARGE"


@pytest.mark.parametrize(("cost", "eligible"), [(None, True), (Decimal("0.01"), False)])
def test_default_budget_considers_long_input_at_two_fifty_per_million(input_limit_runtime, cost, eligible):
    record = input_limit_runtime.save_policy(APP_ID, cost=cost)
    gateway = input_limit_runtime.gateway()
    messages = [ChatMessage(role="user", content="x" * 20000)]

    plan = gateway.bind_snapshot(record, APP_ID, messages, datetime.now(UTC))

    assert bool(plan.policy.models) is eligible


def test_short_request_reservation_and_output_do_not_scale_with_server_ceiling(input_limit_runtime):
    record = input_limit_runtime.save_policy(APP_ID, limit=4096)
    messages = [ChatMessage(role="user", content="Short prompt")]
    at = datetime.now(UTC)
    plans = []
    for ceiling in (2048, 32768):
        config = ActiveRoutingSettings(_env_file=None, max_input_tokens=ceiling)
        gateway = input_limit_runtime.gateway(config, classifier=Mock())
        request = gateway.bind_snapshot(record, APP_ID, messages, at)
        assert request.policy.classifier_cost_units == config.classifier_reservation_for(
            input_token_bound([messages[0].model_dump()]),
        )
        ceiling_plan = gateway.plan_snapshot(record, APP_ID, at)
        assert ceiling_plan.policy.classifier_cost_units == config.classifier_reservation_for(min(ceiling, 4096))
        binding = request.providers[input_limit_runtime.provider.id]._bindings[input_limit_runtime.model.id]
        plans.append((request.policy.models, binding.max_output_tokens, request.policy.classifier_cost_units))
    assert plans[0] == plans[1]


def test_jev_reserves_nothing_for_the_legacy_classifier(input_limit_runtime):
    record = input_limit_runtime.save_policy(APP_ID, smart_routing={"strategy": "balanced"})
    gateway = input_limit_runtime.gateway(classifier=Mock(), smart_router=Mock())
    at = datetime.now(UTC)

    assert gateway.plan_snapshot(record, APP_ID, at).policy.classifier_cost_units == 0
    messages = [ChatMessage(role="user", content="Short prompt")]
    assert gateway.bind_snapshot(record, APP_ID, messages, at).policy.classifier_cost_units == 0


@pytest.mark.parametrize("text", ["ứ" * 50, "a" * 40 + " a@b.co"], ids=["utf8", "pii-expansion"])
def test_input_limit_accounts_for_utf8_and_growth_after_masking(input_limit_runtime, text):
    masked, _ = RequestPII().mask(text)
    ceiling = max(128, 96 + (len(text) if masked == text else len(text.encode("utf-8"))))
    estimate = 96 + max(len(text.encode("utf-8")), len(masked.encode("utf-8")))
    assert estimate > ceiling
    record = input_limit_runtime.save_policy(APP_ID, limit=ceiling)
    gateway = input_limit_runtime.gateway()

    with pytest.raises(RoutingError) as rejected:
        gateway.bind_snapshot(record, APP_ID, [ChatMessage(role="user", content=text)], datetime.now(UTC))

    error = rejected.value
    assert error.code == "INPUT_TOO_LARGE"
    assert f"{estimate} bytes" in error.message
    assert f"{ceiling} bytes" in error.message


@pytest.mark.parametrize("text", [
    "Format this synthetic contact field for record 2: +1 202 555 0102",
    "Format this synthetic contact field for record 4: 000-12-0004",
    "Summarize warehouse dispatch batch capacity-repeat-100-1-1000: 1 orders shipped.",
], ids=["intl-phone", "ssn", "numeric-batch"])
def test_bind_snapshot_reserves_bytes_for_guardrail_pii_expansion(input_limit_runtime, text):
    record = input_limit_runtime.save_policy(APP_ID, limit=4096)
    gateway = input_limit_runtime.gateway()
    guardrail = GuardrailPolicySnapshot(
        version="gp_v1",
        application_id=APP_ID,
        name="Default PII",
        config_hash="hash_gp_v1",
        pii=PiiGuardrailConfig(
            enabled=True,
            input_action="mask",
            output_action="mask",
            entities=("email", "phone", "credit_card", "national_id", "api_key_secret", "ip_address"),
        ),
    )
    messages = [ChatMessage(role="user", content=text)]
    sanitized = evaluate_app_input((guardrail,), messages).sanitized_messages
    assert sanitized[0].content != text
    assert len(sanitized[0].content.encode("utf-8")) > len(text.encode("utf-8"))

    gateway._guardrails_for = lambda _app_id: (guardrail,)
    gateway._read_snapshot = lambda _app_id: record
    routing = gateway._bind_request(APP_ID, messages, datetime.now(UTC))
    binding = routing.providers[input_limit_runtime.provider.id]._bindings[input_limit_runtime.model.id]
    prepared_after_both_masks = RequestPII().mask(sanitized[0].content)[0]

    assert input_token_bound([{"content": sanitized[0].content}]) <= binding.max_input_tokens
    assert input_token_bound([{"content": prepared_after_both_masks}]) <= binding.max_input_tokens

