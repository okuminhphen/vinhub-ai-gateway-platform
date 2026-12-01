import json
from decimal import Decimal

from eval.run_clean_benchmark import GENERATORS, build_generator_arms, generator_diagnostics, repeat_cases


def test_repeat_subset_is_stable_and_excludes_unscored_tool_and_rubric():
    rows = [
        {"case_id": str(i), "grading": grading}
        for i, grading in enumerate(["json", "reference", "json", "tool", "rubric"])
    ]
    assert repeat_cases(rows, 2) == repeat_cases(rows[::-1], 2)
    assert {row["grading"] for row in repeat_cases(rows, 3)} == {"json", "reference"}


def test_compute_reads_partition_usage_and_finish_reasons(tmp_path):
    directory = tmp_path / "gpt6_luna"
    directory.mkdir()

    def write(name, passed, finish="stop"):
        row = {"case_id": "x", "outcome": "success", "answer_pass": passed, "finish_reason": finish,
               "prompt_tokens": 100, "completion_tokens": 100}
        (directory / name).write_text(json.dumps(row) + "\n", encoding="utf-8")

    write("answers_gpt6_luna.jsonl", True, "length")
    write("repeat_1.jsonl", True)
    write("repeat_2.jsonl", False)
    arms = build_generator_arms([{"case_id": "x", "grading": "json"}], tmp_path)
    assert arms["gpt6_luna"]["x"].generator_cost == Decimal(".00006")
    assert GENERATORS["oss120"].price_out == Decimal(".60")
    row = generator_diagnostics(tmp_path)["gpt6_luna"]
    assert (row["length"], row["changed"], row["repeat_comparable"], row["change_rate"]) == (1, 1, 1, 1.)
