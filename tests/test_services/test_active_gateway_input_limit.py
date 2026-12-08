"""Effective F01 input limits and request budget on the active Gateway."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from src.models.f02 import ChatMessage
from src.services.active_gateway import ActiveRoutingSettings
from src.services.playground import RoutingError
from tests.fixtures.f01_input_limit import input_limit_runtime  # noqa: F401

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


@pytest.mark.parametrize(("cost", "eligible"), [(None, True), (Decimal("0.01"), False)])
def test_default_budget_considers_long_input_at_two_fifty_per_million(input_limit_runtime, cost, eligible):
    record = input_limit_runtime.save_policy(APP_ID, cost=cost)
    gateway = input_limit_runtime.gateway()
    messages = [ChatMessage(role="user", content="x" * 20000)]

    plan = gateway.bind_snapshot(record, APP_ID, messages, datetime.now(UTC))

    assert bool(plan.policy.models) is eligible
