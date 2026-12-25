"""Mỗi request đã vào bước định tuyến có đúng một trace với chi phí đúng (FR-013-17, 18)."""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import pytest

from tests.contract.conftest import Harness, model_id, wait_for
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


def test_langfuse_receives_each_request_once(gateway: Harness) -> None:
    """Python tự gửi trace của nó, FastAPI gửi thay cho Go (FR-013-27). Hai đường không được gửi trùng nhau."""
    app = gateway.app(LUNA, GEMINI)
    gateway.upstream.script(LUNA, Reply(status=429))

    first = gateway.trace(gateway.chat(app, "Contact alice@example.test about the plan"))
    second = gateway.trace(gateway.chat(app))
    wait_for(lambda: gateway.upstream.telemetry(second["id"]), "Langfuse never received the trace")
    time.sleep(0.5)

    spans = {span["name"]: _attributes(span) for span in gateway.upstream.telemetry(first["id"])}
    assert len(spans) == len(gateway.upstream.telemetry(first["id"]))
    assert spans.keys() - {"classifier"} == {
        "gateway.route", "routing_decision", "provider_attempt_1", "provider_attempt_2",
    }
    root = {name.removeprefix("langfuse.trace.metadata."): value for name, value in spans["gateway.route"].items()}
    assert root["gateway_request_id"] == first["id"] and root["application_id"] == app.id
    assert (root["status"], root["fallback_used"], root["attempt_count"]) == ("success", True, "2")
    assert (root["selected_model"], root["actual_model"]) == (model_id(LUNA), model_id(GEMINI))
    assert Decimal(root["estimated_cost_usd"]) == Decimal(first["estimated_cost_usd"])
    assert root["pii_masked_count"] == "1"
    assert spans["provider_attempt_1"]["langfuse.observation.metadata.error_code"] == "PROVIDER_RATE_LIMITED"
    assert spans["provider_attempt_2"]["gen_ai.request.model"] == model_id(GEMINI)
    assert [span["name"] for span in gateway.upstream.telemetry(second["id"])].count("gateway.route") == 1
    for private in ("alice@example.test", "about the plan", "Synthetic answer"):
        assert private not in str(gateway.upstream.spans)


def _attributes(span: dict[str, Any]) -> dict[str, Any]:
    return {item["key"]: next(iter(item["value"].values())) for item in span["attributes"]}


def test_requests_rejected_before_routing_have_no_trace(gateway: Harness) -> None:
    app = gateway.app(LUNA)
    body = {"model": "auto", "messages": [{"role": "user", "content": "Hello"}]}
    rejected = [{"messages": []}, {"stream": True}, {"functions": []}, {"tools": [TOOL, TOOL]}, {"model": "nope"}]
    for change in rejected:
        assert gateway.http.post(CHAT, headers=app.headers, json=body | change).is_client_error

    answered = gateway.trace(gateway.chat(app))

    time.sleep(0.5)
    assert gateway.trace_ids(app) == [answered["id"]]
