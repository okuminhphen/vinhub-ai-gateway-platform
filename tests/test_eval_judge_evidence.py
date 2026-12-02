import hashlib
import json

from eval.calibrate_router_judge import (
    approved_calibration,
    ballot_split,
    judge_config_sha256,
    score_partitions,
    score_v3,
)
from eval.judge_evidence import evidence_flags


def test_v2_requires_literal_evidence_for_every_pass():
    content = json.dumps({"criteria": [
        {"passed": True, "evidence": "passes all checks"},
        {"passed": True, "evidence": ""},
        {"passed": True, "evidence": "fabricated"},
        {"passed": False, "evidence": "passes all checks"},
    ]})
    assert evidence_flags(content, "It passes all\nchecks today.", 4) == [True, False, False, False]


def test_calibration_only_writes_when_check_partition_passes(tmp_path):
    ids = [f"R{i:03}" for i in range(60)]
    cohorts = ballot_split(ids)
    assert len(cohorts["tune"]) == len(cohorts["check"]) == 30
    assert not set(cohorts["tune"]) & set(cohorts["check"])
    assert ballot_split(ids[::-1]) == cohorts
    path = tmp_path / "ballot.json"
    path.write_text(json.dumps({"items": [{"sample": i} for i in ids]}), encoding="utf-8")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    truth = {sample: i % 2 == 0 for i, sample in enumerate(ids)}
    key = tmp_path / "v1.json"
    key.write_text(json.dumps({"ratings": truth, "ballot_sha256": digest,
                              "judge_config_sha256": judge_config_sha256()}), encoding="utf-8")
    ratings = [tmp_path / name for name in ("human.json", "llm.json")]
    for item in ratings:
        item.write_text(json.dumps({"ratings": truth}), encoding="utf-8")
    reviewed = [tmp_path / f"{p}.json" for p in cohorts]

    def write_scores(invert_check):
        for part, output in zip(cohorts, reviewed, strict=True):
            output.write_text(json.dumps({
                "version": "v2", "partition": part, "ballot_sha256": digest,
                "judge_config_sha256": judge_config_sha256("v2"),
                "ratings": {sample: truth[sample] ^ (part == "check" and invert_check)
                            for sample in cohorts[part]},
            }), encoding="utf-8")

    out = tmp_path / "calibration.json"
    write_scores(True)
    assert not score_partitions(path, key, ratings, reviewed, out)["passed"]
    assert not out.exists()
    write_scores(False)
    assert score_partitions(path, key, ratings, reviewed, out)["passed"]
    assert out.is_file()


def test_v3a_normalizes_quotes_and_only_requires_affirmative_evidence():
    content = json.dumps({"criteria": [
        {"passed": True, "evidence": "CỔNG 22"},
        {"passed": True, "evidence": ""},
        {"passed": True, "evidence": ""},
        {"passed": True, "evidence": ""},
        {"passed": True, "evidence": "cổng 443"},
        {"passed": False, "evidence": ""},
    ]})
    criteria = ["Nêu cổng 22", "Không khẳng định số liệu", "Câu chữ gọn", "Đưa số ticket",
                "Nêu cổng 443", "Đúng giọng điệu"]
    assert evidence_flags(content, "Chọn **cổng** 22.", 6, version="v3a",
                          criteria_text=criteria) == [True, True, True, False, False, False]


def test_v3_selects_on_tune_and_only_publishes_after_full_check(tmp_path):
    ids = [f"R{i:03}" for i in range(60)]
    cohorts = ballot_split(ids)
    ballot = tmp_path / "ballot.json"
    ballot.write_text(json.dumps({"items": [{"sample": i} for i in ids]}), encoding="utf-8")
    digest = hashlib.sha256(ballot.read_bytes()).hexdigest()
    truth = {i: n % 2 == 0 for n, i in enumerate(ids)}
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"ratings": truth, "ballot_sha256": digest,
                                  "judge_config_sha256": judge_config_sha256()}), encoding="utf-8")
    ratings = [tmp_path / file for file in ("rater-human.json", "rater-a.json")]
    for path in ratings:
        path.write_text(json.dumps({"ratings": truth}), encoding="utf-8")

    def review(version, part, invert=False):
        path = tmp_path / f"{version}-{part}.json"
        path.write_text(json.dumps({
            "version": version, "partition": part, "ballot_sha256": digest,
            "judge_config_sha256": judge_config_sha256(version),
            "ratings": {sample: truth[sample] ^ invert for sample in cohorts[part]},
        }), encoding="utf-8")
        return path

    tune = [review("v3a", "tune", True), review("v3b", "tune")]
    out = tmp_path / "calibration.json"
    result = score_v3(ballot, legacy, ratings, tune, out)
    assert result["judge_version"] == "v3b" and not result["passed"] and not out.exists()
    result = score_v3(ballot, legacy, ratings, [*tune, review("v3b", "check", True)], out)
    assert not result["passed"] and not out.exists()
    result = score_v3(ballot, legacy, ratings, [*tune, review("v3b", "check")], out)
    assert result["passed"] and approved_calibration(out)
    assert result["splits"]["all"]["v3a"] is None
    assert result["splits"]["all"]["v3b"]["pairs"] == 60
