import numpy as np
import pytest

from irt_router.features.request import parse_request_parts
from irt_router.policy.context import describe, select
from irt_router.policy.semantic import enrich, normalize


def request(text):
    return {"messages": [{"role": "user", "content": text}]}


def profile(req):
    return describe(req, parse_request_parts(req), "chung", "knowledge_qa", 0.12, {})


def test_normalization_does_not_change_request():
    req = request("Nêu tên một nhạc cụ.")
    assert normalize(req) == normalize(request("Nêu tên một nhạc cụ"))
    assert req == request("Nêu tên một nhạc cụ.")
    assert normalize(request("API là gì?")) == normalize(request("API là gì"))


def test_normalization_keeps_interrogative_intent():
    question = "Một bộ bút giá 24 nghìn đồng. Cần bao nhiêu tiền để mua ba bộ?"
    assert normalize(request(question)) == request(question)
    assert normalize(request(question[:-1])) == request(question)
    assert normalize(request("How much does it cost?")) == request("How much does it cost?")
    assert normalize(request("Hãy mô tả đoạn mã `sum(x)`.")) == request("Hãy mô tả đoạn mã `sum(x)`.")


@pytest.mark.parametrize(
    "extra",
    [
        {"tools": [{"type": "function"}]},
        {"response_format": {"type": "json_object"}},
        {"messages": [{"role": "system", "content": "history"}, *request("Trả lời gọn.")["messages"]]},
        {"messages": [*request("Tiếp tục.")["messages"], *request("Trả lời gọn.")["messages"]]},
    ],
)
def test_abstain_on_context_and_format(extra, monkeypatch):
    req = {**request("Trả lời gọn."), **extra}
    assert normalize(req) == req
    assert "semantic_score" not in classify(req, monkeypatch)


def classify(req, monkeypatch):
    class Classifier:
        def predict_proba(self, _):
            return np.array([[0.9, 0.1, 0, 0, 0]])

    monkeypatch.setattr("irt_router.policy.semantic.features", lambda *args: None)
    info = profile(req)
    enrich({"center": None, "words": None, "clf": Classifier()}, None, [parse_request_parts(req)], [info])
    return info


def test_risk_cannot_be_downgraded_to_easy(monkeypatch):
    result = classify(request("Tư vấn pháp lý cho bên bán."), monkeypatch)
    assert result["risk"] == "high"
    assert result["complexity"] == "hard"
    assert "semantic_score" not in classify(request("Giá vàng hôm nay ra sao?"), monkeypatch)


def test_quality_upgrade_within_filtered_pool():
    info = {**profile(request("Bài tập")), "complexity": "extreme", "confidence": 0.85, "semantic_score": 4.5}
    pool = ["a", "b", "c"]
    prices = {"a": 0.001, "b": 0.004, "c": 0.009}
    scores = {"a": 0.82, "b": 0.93, "c": 0.99}
    assert select(info, pool, scores, prices, 0.815, "a") == ("b", "semantic_quality")
    assert select(info, ["a", "c"], scores, prices, 0.815, "a") == ("a", "")
    info["confidence"] = 0.4
    assert select(info, pool, scores, prices, 0.815, "a") == ("a", "")


def test_economy_respects_floor():
    info = {**profile(request("Một ví dụ")), "complexity": "easy", "confidence": 0.8, "semantic_score": 1.2}
    pool = ["a", "b", "c"]
    prices = {"a": 0.001, "b": 0.004, "c": 0.009}
    scores = {"a": 0.8, "b": 0.9, "c": 0.95}
    assert select(info, pool, scores, prices, 0.815, "c") == ("b", "semantic_easy")
    assert select(info, pool, scores, prices, 0.92, "c") == ("c", "")
