import json

import pytest

from eval.calibrate_router_judge import (
    COUNT,
    SCHEMA,
    approved_calibration,
    compute_calibration,
    export_ballots,
    judge_config_sha256,
    sha,
)
from eval.run_clean_benchmark import JUDGE_MODEL, rubric_hash


def dump(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_export_and_calibrate_sixty_blinded_dev_rubric_results(tmp_path, monkeypatch):
    monkeypatch.setattr("eval.calibrate_router_judge.ROOT", tmp_path)
    cases, reviews, responses = [], [], []
    for i in range(COUNT):
        case_id, response = f"dev-{i}", f"Nội dung tổng hợp {i}"
        rubric = ["Đủ bước", "Nêu điều kiện"]
        cases.append({"case_id": case_id, "prompt": f"Xử lý đầu việc {i}", "rubric": rubric,
                      "split": "dev", "grading": "rubric"})
        digest = sha(response.encode())
        reviews.append({"case_id": case_id, "response_sha256": digest, "rubric_sha256": rubric_hash(rubric),
                        "judge_model": JUDGE_MODEL, "verdict": i % 2 == 0})
        responses.append({"case_id": case_id, "arm": "gpt54_mini", "response_sha256": digest,
                          "redacted_response": response})
    dataset = tmp_path / "dev.jsonl"
    for path, rows in ((dataset, cases), (tmp_path / "judge_reviews.jsonl", reviews),
                       (tmp_path / "rubric_responses.jsonl", responses)):
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    packet = tmp_path / "packet"
    assert export_ballots(dataset, tmp_path, packet) == COUNT
    ballot, key = packet / "ballot.json", packet / "judge-key.json"
    assert "verdict" not in ballot.read_text(encoding="utf-8")
    assert "dev-0" not in ballot.read_text(encoding="utf-8")
    scores = json.loads(key.read_bytes())["ratings"]
    human_a = dump(tmp_path / "a.json", {"rater": "A", "ratings": scores})
    human_b = dump(tmp_path / "b.json", {"rater": "B", "ratings": scores})
    out = tmp_path / "calibration.json"
    result = compute_calibration(ballot, key, [human_a, human_b], out)
    assert result["pooled"] == {"pairs": 120, "agreement": 1., "kappa": 1.}
    assert result["passed"] is True and approved_calibration(out) == sha(out.read_bytes())
    with pytest.raises(ValueError, match="hai người"):
        compute_calibration(ballot, key, [human_a, human_a], tmp_path / "invalid.json")


def test_failed_or_wrong_judge_calibration_is_rejected(tmp_path):
    data = {"schema": SCHEMA, "items": COUNT, "raters": 2, "judge_config_sha256": judge_config_sha256(),
            "pooled": {"pairs": 120, "agreement": .84, "kappa": .59}, "passed": True}
    with pytest.raises(ValueError, match="chưa có"):
        approved_calibration(dump(tmp_path / "fail.json", data))
    data["pooled"]["kappa"] = .6
    approved_calibration(dump(tmp_path / "pass.json", data))
    data["judge_config_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="chưa có"):
        approved_calibration(dump(tmp_path / "drift.json", data))
