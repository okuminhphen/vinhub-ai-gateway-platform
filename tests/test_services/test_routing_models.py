"""Unit test kiểu dữ liệu F01 (T002) — ràng buộc snapshot policy và kết quả."""

import dataclasses

import pytest

from src.models.routing import (
    PUBLIC_ERROR_MESSAGES,
    CallerContext,
    ModelCandidate,
    OutboundPayload,
    PendingAttempt,
    PolicySnapshot,
    RequestBudget,
    RoutingRequest,
    RoutingResult,
)


def _models():
    return (
        ModelCandidate("A1", "provider-a", external=True, max_latency_ms=100, cost_units=30),
        ModelCandidate("A2", "provider-a-internal", external=False, max_latency_ms=100, cost_units=30),
    )


def _policy(**overrides):
    kwargs = dict(
        version="P1",
        app_id="app-1",
        models=_models(),
        routes={"easy": ("A1", "A2"), "medium": ("A2",), "hard": ("A2", "A1")},
        uncertain_difficulty="hard",
        max_latency_ms=350,
        max_cost_units=100,
    )
    kwargs.update(overrides)
    return PolicySnapshot(**kwargs)


class TestPolicySnapshot:
    def test_valid_policy_is_immutable(self):
        policy = _policy()
        assert policy.route_for("easy") == ("A1", "A2")
        assert policy.model("A2").external is False
        with pytest.raises(dataclasses.FrozenInstanceError):
            policy.version = "P2"
        with pytest.raises(TypeError):
            policy.routes["easy"] = ("A2",)

    def test_uncertain_difficulty_must_be_a_label(self):
        with pytest.raises(ValueError, match="uncertain_difficulty"):
            _policy(uncertain_difficulty="unknown")

    def test_each_label_needs_its_own_route(self):
        with pytest.raises(ValueError, match="thiếu tuyến"):
            _policy(routes={"easy": ("A1",), "hard": ("A2",)})

    def test_route_must_reference_registered_model(self):
        with pytest.raises(ValueError, match="chưa đăng ký"):
            _policy(routes={"easy": ("A1", "Z9"), "medium": ("A2",), "hard": ("A2",)})

    def test_model_ids_are_unique(self):
        duplicated = _models() + (ModelCandidate("A1", "provider-b", True, 50, 10),)
        with pytest.raises(ValueError, match="trùng"):
            _policy(models=duplicated)

    def test_duplicate_entry_in_route_is_allowed(self):
        policy = _policy(routes={"easy": ("A1", "A1", "A2"), "medium": ("A2",), "hard": ("A2",)})
        assert policy.route_for("easy") == ("A1", "A1", "A2")


class TestModelCandidate:
    @pytest.mark.parametrize("latency", [0, -1])
    def test_latency_must_be_positive(self, latency):
        with pytest.raises(ValueError, match="thời gian chờ"):
            ModelCandidate("A1", "provider-a", True, latency, 10)

    def test_cost_cannot_be_negative(self):
        with pytest.raises(ValueError, match="chi phí"):
            ModelCandidate("A1", "provider-a", True, 100, -1)


class TestRoutingResult:
    def test_success_has_only_answer(self):
        result = RoutingResult.ok("req-1", "xin chào")
        assert result.status == "success" and result.error_code is None

    def test_error_uses_public_message(self):
        result = RoutingResult.fail("req-1", "no_route")
        assert result.answer is None
        assert result.error_message == PUBLIC_ERROR_MESSAGES["no_route"]

    def test_cannot_mix_answer_and_error(self):
        with pytest.raises(ValueError):
            RoutingResult(request_id="r", status="success", answer="x", error_code="no_route")

    def test_error_message_cannot_carry_internal_detail(self):
        with pytest.raises(ValueError):
            RoutingResult(request_id="r", status="error", error_code="provider_error", error_message="sk-secret leaked")


class TestCallerAndRequest:
    def test_engineer_only_accesses_granted_apps(self):
        caller = CallerContext("u1", "ai_engineer", frozenset({"app-1"}))
        assert caller.can_access_app("app-1")
        assert not caller.can_access_app("app-2")

    def test_system_wide_flag_only_applies_to_admin(self):
        assert CallerContext("admin", "admin", system_wide=True).can_access_app("any-app")
        assert not CallerContext("u1", "ai_engineer", system_wide=True).can_access_app("any-app")

    @pytest.mark.parametrize("prompt", ["", "   ", "\n\t"])
    def test_request_rejects_blank_prompt(self, prompt):
        with pytest.raises(ValueError):
            RoutingRequest("req-1", "app-1", prompt)


class TestRequestBudget:
    """Hạn toàn request, chi phí đã dùng và biên bằng/thiếu 1 đơn vị (FR-004)."""

    def _budget(self, deadline=350, cost=100):
        return RequestBudget(started_ms=0, deadline_ms=deadline, cost_limit=cost)

    def test_starts_from_policy(self):
        budget = RequestBudget.start(10, _policy())
        assert (budget.deadline_ms, budget.cost_limit, budget.cost_spent) == (360, 100, 0)

    @pytest.mark.parametrize(("deadline", "expected"), [(140, None), (139, "insufficient_time")])
    def test_time_equal_to_remaining_is_allowed(self, deadline, expected):
        a2 = ModelCandidate("A2", "p", False, 40, 30)
        assert self._budget(deadline=deadline).check(a2, now_ms=100) == expected

    @pytest.mark.parametrize(("limit", "expected"), [(100, None), (99, "insufficient_cost")])
    def test_cost_equal_to_remaining_is_allowed(self, limit, expected):
        budget = self._budget(cost=limit)
        budget.charge(ModelCandidate("A1", "p", True, 100, 30))
        assert budget.check(ModelCandidate("B1", "p", True, 100, 70), now_ms=100) == expected

    def test_no_attempt_once_deadline_reached(self):
        budget = self._budget(deadline=100)
        assert budget.expired(100)
        assert budget.check(ModelCandidate("A2", "p", False, 1, 0), now_ms=100) == "deadline_exhausted"

    def test_charge_keeps_cost_even_if_attempt_times_out(self):
        budget = self._budget()
        budget.charge(ModelCandidate("A1", "p", True, 100, 30))
        assert budget.remaining_cost == 70
        with pytest.raises(ValueError):
            budget.charge(ModelCandidate("B1", "p", True, 100, 80))


class TestPendingAttempt:
    def test_attempt_closes_once(self):
        attempt = PendingAttempt(1, "A1", "provider-a", started_ms=0, cost_units=30)
        closed = attempt.close("timeout", 100)
        assert (closed.outcome, closed.ended_ms, closed.cost_units) == ("timeout", 100, 30)
        with pytest.raises(RuntimeError, match="đã đóng"):
            attempt.close("success", 120)
        assert attempt.closed.outcome == "timeout"


class TestOutboundPayload:
    def test_allowed_payload_needs_content(self):
        with pytest.raises(ValueError):
            OutboundPayload(1, "A1", allowed=True)

    def test_denied_payload_holds_no_content(self):
        with pytest.raises(ValueError):
            OutboundPayload(1, "A1", allowed=False, content="mai@example.test")
        assert OutboundPayload.deny(1, "A1").content is None

    def test_content_is_hidden_from_repr(self):
        payload = OutboundPayload(1, "A1", allowed=True, content="[EMAIL] xin chào")
        assert "[EMAIL]" not in repr(payload)
