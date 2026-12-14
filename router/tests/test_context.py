"""V5-only decisions should preserve policy controls and caller payloads."""

import pytest

from irt_router import paths
from irt_router.features.request import parse_request_parts
from irt_router.policy.context import canonical, describe, select
from irt_router.policy.engine import PolicyEngine, load_policies
from irt_router.registry.models import build_state, read_registry


def request(text):
    return {"messages": [{"role": "user", "content": text}]}


def profile(req, rate=0.1):
    return describe(req, parse_request_parts(req), "chung", "chat", rate, {})


def test_canonical_only_changes_predictor_input():
    req = request("API là gì")
    assert canonical(req) == request("API là gì?")
    assert req["messages"][0]["content"] == "API là gì"
    assert profile(req)["domain"] == "ky_thuat"
    assert profile(req)["simple"]
    assert not profile(request("Phân tích rủi ro hợp đồng là gì?"))["simple"]


@pytest.mark.parametrize(
    "extra",
    [
        {"tools": [{"type": "function"}]},
        {"response_format": {"type": "json_object"}},
        {"messages": [{"role": "system", "content": "context"}, *request("API là gì")["messages"]]},
        {"messages": [*request("SQL là gì")["messages"], *request("API là gì")["messages"]]},
    ],
)
def test_does_not_shorten_context(extra):
    req = {**request("API là gì"), **extra}
    assert canonical(req) == req
    assert not profile(req)["simple"]


def test_risk_and_data_requirements():
    live = profile(request("Giá vàng hôm nay là gì?"))
    assert live["capability"] == "external_data" and not live["simple"]
    urgent = profile(request("Cấp cứu là gì?"))
    assert urgent["risk"] == "critical" and not urgent["simple"]
    assert profile(request("Chứng minh giả thuyết này."))["complexity"] == "extreme"
    assert profile(request("Kiểm tra xung đột giữa các điều khoản bồi thường."))["risk"] == "high"


def test_quality_gain_requires_bounded_cost():
    info = profile(request("Phân tích rủi ro đầu tư."))
    costs = {"basic": 0.002, "better": 0.0035, "costly": 0.015}
    prob = {"basic": 0.85, "better": 0.91, "costly": 0.99}
    assert select(info, list(prob), prob, costs, 0.815, "basic") == ("better", "quality")
    prob["better"] = 0.86
    assert select(info, list(prob), prob, costs, 0.815, "basic") == ("basic", "")


def test_domain_evidence_only_breaks_close_ties():
    info = profile(request("Viết hàm đổi đơn vị."))
    info["advantage"] = {"a": -0.05, "b": 0.05}
    assert select(info, ["a", "b"], {"a": 0.91, "b": 0.90}, {"a": 2, "b": 1}, 0.815, "a") == ("b", "domain_task")
    assert select(info, ["a", "b"], {"a": 0.91, "b": 0.80}, {"a": 2, "b": 1}, 0.815, "a") == ("a", "")


def test_policy_filters_before_simple_routing():
    reg = read_registry(paths.REGISTRY_PATH)
    state = build_state(reg, reg["groups"])
    engine = PolicyEngine(
        load_policies(), state, {m: row["mean_out_tokens_by_group"] for m, row in state["by_name"].items()}
    )
    req = request("API là gì")
    info = profile(req)
    sol, luna = "chat-gpt-6.2-sol", "gpt-5.6-luna"
    p = {m: 0.99 if m == sol else 0.85 for m in engine.order_cheap}
    req["metadata"] = {"candidates": [sol, luna]}
    args = req, p, {"Kiến thức": 1.0}
    assert engine.decide(*args, profile=info)["model"] == luna
    for headers in (
        {"x-router-tau": "0.98"},
        {"x-router-mode": "dam_bao"},
        {"x-router-selection-rule": "lambda"},
        {"x-router-max-latency-ms": "1"},
        {"x-router-max-cost-usd": "0.0000001"},
    ):
        assert engine.decide(*args, headers, profile=info) == engine.decide(*args, headers)
    req["metadata"] = {"candidates": [sol]}
    assert engine.decide(*args, profile=info)["model"] == sol
