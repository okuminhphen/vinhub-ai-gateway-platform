"""Mỗi request đã vào bước định tuyến có đúng một trace với chi phí đúng (FR-013-17, 18)."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest

from tests.contract.conftest import Harness, model_id
from tests.contract.mock_upstream import Reply
from tests.contract.test_completions import GEMINI, LUNA
from tests.contract.test_entry import CHAT, TOOL

pytestmark = pytest.mark.usefixtures("answered_without_python")


def test_successful_request(gateway: Harness) -> None:
    app = gateway.app(LUNA, GEMINI)

    response = gateway.chat(app)
    trace = gateway.trace(response)

    assert trace["id"] == response.headers["x-request-id"]
    assert trace["application_id"] == app.id
    assert (trace["status"], trace["error_code"], trace["fallback_used"]) == ("success", None, False)
    assert trace["classification"] is None
    assert trace["usage"] == {"prompt_tokens": 20, "completion_tokens": 40, "total_tokens": 60}
    assert Decimal(trace["estimated_cost_usd"]) == Decimal(trace["recorded_cost_usd"]) == Decimal("0.000052")
    assert trace["auxiliary_calls"] == []
    [attempt] = trace["attempts"]
    assert (attempt["model_id"], attempt["attempt_number"], attempt["status"]) == (model_id(LUNA), 1, "success")
    assert attempt["usage"] == trace["usage"]
    assert Decimal(attempt["estimated_cost_usd"]) == Decimal("0.000052")
    assert "Hello" not in str(trace)
    assert gateway.trace_ids(app) == [trace["id"]]


def test_cost_covers_every_attempt(gateway: Harness) -> None:
    """Lượt 429 không sinh token nên chi phí bằng 0. Lượt 500 không rõ đã tốn bao nhiêu nên tổng là không rõ."""
    app = gateway.app(LUNA, GEMINI)
    gateway.upstream.script(LUNA, Reply(status=429), Reply(status=500))

    limited, broken = gateway.trace(gateway.chat(app)), gateway.trace(gateway.chat(app))

    # 20 token vào giá 0,25 USD và 40 token ra giá 1,5 USD cho mỗi triệu token.
    assert Decimal(limited["estimated_cost_usd"]) == Decimal("0.000065")
    assert [attempt["estimated_cost_usd"] for attempt in broken["attempts"]][0] is None
    assert broken["estimated_cost_usd"] is None


def test_failed_request(gateway: Harness) -> None:
    app = gateway.app(LUNA, policy={"fallback_on": ["auth"]})
    gateway.upstream.script(LUNA, Reply(status=500))

    trace = gateway.trace(gateway.chat(app))

    assert (trace["status"], trace["error_code"]) == ("error", "PROVIDER_ERROR")
    assert trace["routing"]["selected_model"] == model_id(LUNA)
    assert trace["routing"]["actual_model"] is None
    assert gateway.trace_ids(app) == [trace["id"]]


def test_requests_rejected_before_routing_have_no_trace(gateway: Harness) -> None:
    app = gateway.app(LUNA)
    body = {"model": "auto", "messages": [{"role": "user", "content": "Hello"}]}
    rejected = [{"messages": []}, {"stream": True}, {"functions": []}, {"tools": [TOOL, TOOL]}, {"model": "nope"}]
    for change in rejected:
        assert gateway.http.post(CHAT, headers=app.headers, json=body | change).is_client_error

    answered = gateway.trace(gateway.chat(app))

    time.sleep(0.5)
    assert gateway.trace_ids(app) == [answered["id"]]
