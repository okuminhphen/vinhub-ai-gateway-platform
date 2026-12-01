import re
from uuid import UUID

import pytest

from src.services.active_gateway import ActiveRoutingSettings
from src.services.prompt_routing import ProviderCallError, RequestPII, UnsafeContentError, count_pii_redactions
from tests.conftest import F01_APP


def test_tokens_are_scoped_to_one_request_and_never_restore_secrets():
    earlier = RequestPII()
    later = RequestPII()
    previous, count = earlier.mask("old@example.test")
    current, _ = later.mask("new@example.test")
    assert count == 1 and re.fullmatch(r"\[EMAIL_1_[a-p]{16}\]", previous)
    assert previous != current
    assert later.publish(f"{previous} {current} [EMAIL_1]", "mask") == f"{previous} new@example.test [EMAIL_1]"
    secret, count = earlier.mask("password=synthetic-hidden-string")
    assert secret == "[SECRET]" and count == 1
    assert earlier.publish(secret, "off") == "[SECRET]"


def test_request_nonce_never_looks_like_pii_during_the_second_mask(monkeypatch):
    monkeypatch.setattr("src.services.prompt_routing.uuid.uuid4", lambda: UUID(hex="001099012345abcdfedcba9876543210"))
    pii = RequestPII()
    token, count = pii.mask("user@example.test")
    assert count == 1
    assert count_pii_redactions(token) == (token, 0)
    assert pii.publish(token, "block") == "user@example.test"


@pytest.mark.parametrize(("mode", "generated"), [
    ("mask", "[PHONE]"), ("off", "0912 345 678"), ("block", None),
])
def test_model_generated_pii_uses_response_mode(mode, generated):
    request_pii = RequestPII()
    token, _ = request_pii.mask("client@example.test")
    assert request_pii.publish(token, mode) == "client@example.test"
    raw = f"Client {token}; hotline 0912 345 678"
    if generated is None:
        with pytest.raises(UnsafeContentError):
            request_pii.publish(raw, mode)
    else:
        assert request_pii.publish(raw, mode) == f"Client client@example.test; hotline {generated}"


async def test_numbered_pii_follows_fallback_and_only_returns_to_caller(routing_env, monkeypatch):
    routing_env.use_policy("P1", numbered_pii=True)
    calls = []

    async def primary(_model, payload):
        calls.append(payload)
        raise ProviderCallError("server_error")

    async def fallback(_model, payload):
        calls.append(payload)
        return payload

    monkeypatch.setattr(routing_env.providers["provider-a"], "invoke", primary)
    monkeypatch.setattr(routing_env.providers["provider-b"], "invoke", fallback)
    router = routing_env.make_router()
    prompt = "Chuyển 2 giờ thành phút cho contact@example.test"
    result = await router.route_prompt(routing_env.engineer, F01_APP, prompt)
    assert result.answer == prompt
    assert len(calls) == 2 and calls[0] == calls[1]
    assert "contact@example.test" not in calls[0] and "[EMAIL_1_" in calls[0]
    assert router.traces.get(result.request_id).pii_masked_count == 1


def test_response_pii_override_is_per_app_and_changes_fingerprint_only_with_custom_mode():
    base = ActiveRoutingSettings(_env_file=None)
    explicit = ActiveRoutingSettings(response_pii_filter="mask", _env_file=None)
    custom = ActiveRoutingSettings(response_pii_filter_overrides="app2:block, app1:off", _env_file=None)
    assert [custom.pii_mode_for(key) for key in ("app1", "app2", "app3")] == ["off", "block", "mask"]
    args = {"classifier_available": False, "environment": "development"}
    assert base.fingerprint(**args) == explicit.fingerprint(**args) != custom.fingerprint(**args)
