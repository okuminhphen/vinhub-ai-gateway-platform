import json
from pathlib import Path

import pytest

from eval.export_reference_v2_diff import export_diff
from eval.reference_scoring import json_extra_keys, score_reference_v2
from eval.routing_suite import score_reference


@pytest.mark.parametrize(("answer", "expected", "prompt"), [
    ("Giải thích trước.\n**Kết quả:** $150\\,\\text{phút}$.", "150 phút", ""),
    ("Giải thích trước.\nVậy:\n**ping**", "ping", ""),
    ("Giải thích trước.\n=> ping\nXin cảm ơn.", "ping", ""),
    ("Giải thích trước.\n**ping**", "ping", ""),
    ("Một cách tính.\nTổng cộng là 150 phút.", "150 phút", ""),
    ("Tổng cộng là 150 phút. Cảm ơn bạn.", "150 phút", ""),
    ("Đầu tiên alpha.\nTiếp theo beta.", "alpha; beta", "Sắp xếp theo thứ tự"),
])
def test_reference_v2_accepts_conclusions_and_lists(answer, expected, prompt):
    assert not score_reference(answer, expected)
    assert score_reference_v2(answer, expected, prompt)


@pytest.mark.parametrize(("answer", "expected", "prompt"), [
    ("Kết quả: ping hoặc format", "ping", ""),
    ("Kết quả: 151 phút", "150 phút", ""),
    ("Kết quả: 150 giờ", "150 phút", ""),
    ("Kết quả: 100 phút, 150 phút", "150 phút", ""),
    ("Kết quả: 150 phút\nSửa lại: 151 phút.", "150 phút", ""),
    ("beta; alpha", "alpha; beta", "Sắp xếp theo thứ tự"),
    ("chữ alphabeta", "alpha; beta", ""),
])
def test_reference_v2_rejects_wrong_or_ambiguous_answers(answer, expected, prompt):
    assert not score_reference_v2(answer, expected, prompt)


def test_extra_json_keys_are_diagnostic_only():
    assert json_extra_keys('{"a": 1, "b": 2}', {"a": 1})
    assert not json_extra_keys('{"a": true, "b": 2}', {"a": 1})
    assert not json_extra_keys('{"a": 1, "a": 1, "b": 2}', {"a": 1})
    assert not json_extra_keys('{"a": 1}', {"a": 1})


def test_audit_exports_only_changed_dev_responses(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    matrix = Path("data/matrix")
    arm = matrix / "gpt54"
    arm.mkdir(parents=True)
    dataset = Path("dev.jsonl")
    good = {"case_id": "a", "split": "dev", "grading": "reference", "prompt": "Kiểm tra", "answer": "ping"}
    dataset.write_text(json.dumps(good) + "\n", encoding="utf-8")
    captured = {"case_id": "a", "outcome": "success", "dev_response": "Để kiểm tra kết nối.\nKết quả: ping"}
    (arm / "answers_gpt54.jsonl").write_text(json.dumps(captured) + "\n", encoding="utf-8")
    destination = Path("data/audit/scorer-v2-diff.jsonl")
    assert export_diff(dataset, matrix, destination, ["gpt54"]) == {"gpt54": 1}
    result = json.loads(destination.read_bytes())
    assert (result["prompt"], result["expected_answer"], result["response"]) == (
        good["prompt"], good["answer"], captured["dev_response"],
    )
