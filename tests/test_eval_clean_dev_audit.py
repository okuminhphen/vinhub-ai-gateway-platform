import json
from pathlib import Path

import pytest

from eval.export_clean_dev_audit import export_audit


def test_audit_exports_only_scored_failures_with_captured_dev_answers(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    dataset = Path("dev.jsonl")
    matrix = Path("data/matrix")
    arm = matrix / "gpt54_mini"
    arm.mkdir(parents=True)
    cases, answers = [], []
    for grading, count in (("reference", 25), ("json", 15), ("tool", 5)):
        for index in range(count):
            case_id = f"{grading}-{index}"
            cases.append({"case_id": case_id, "split": "dev", "grading": grading, "domain": "it-helpdesk",
                          "prompt": f"question-{case_id}", "answer": {"answer": index} if grading == "json" else "answer"})
            answers.append({"case_id": case_id, "answer_pass": index == 0, "outcome": "success",
                            "dev_response": f"response-{case_id}"})
    answers[1]["outcome"] = "provider_error"
    answers[2].pop("dev_response")
    dataset.write_text("\n".join(map(json.dumps, cases)) + "\n", encoding="utf-8")
    (arm / "answers_gpt54_mini.jsonl").write_text("\n".join(map(json.dumps, answers)) + "\n", encoding="utf-8")

    out = Path("data/audit")
    assert export_audit(dataset, matrix, out, ["gpt54_mini"]) == {"gpt54_mini": {"reference": 20, "json": 10}}
    rows = [json.loads(line) for line in (out / "gpt54_mini.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(row["case_id"] not in {"reference-0", "reference-1", "reference-2", "json-0"} for row in rows)
    assert all(row["prompt"] and row["expected_answer"] and row["response"] for row in rows)


def test_audit_refuses_output_outside_data(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError, match="data/"):
        export_audit(Path("dev.jsonl"), Path("data/matrix"), Path("eval/results/audit"), ["gpt54_mini"])
