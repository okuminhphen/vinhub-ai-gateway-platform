import json
from decimal import Decimal

from eval.guarded import BudgetLedger
from eval.outcomes import read_rows
from eval.pilot_data import Pilot
from eval.run_clean_benchmark import (
    GENERATORS,
    build_generator_arms,
    generator_diagnostics,
    repeat_cases,
    run_generator_arm,
)
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion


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


async def test_dev_tool_through_f01_keeps_verdict_and_adds_usage(tmp_path, monkeypatch):
    pilot = Pilot("it-helpdesk")
    fixture = next(case for case in pilot.cases("dev") if case.calls)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", pilot.app_id)
    replies = iter([*fixture.calls, fixture.answer])

    class Provider:
        async def invoke(self, model, payload):
            assert model == "gpt6_luna" and json.loads(payload)["messages"]
            usage = TokenUsage(prompt_tokens=50, completion_tokens=20, total_tokens=70)
            return ProviderCompletion(json.dumps(next(replies)), usage)

    row = {
        "case_id": fixture.case_id, "lineage": fixture.lineage, "app_id": pilot.app_id, "domain": "it-helpdesk",
        "grading": "tool", "db": "eval/datasets/routing_pilot/it-helpdesk/db.json",
        "prompt": fixture.prompt, "answer": fixture.answer, "calls": fixture.calls,
        "difficulty": fixture.difficulty, "task_type": fixture.task_type,
    }
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal(".1"))
    assert await run_generator_arm(GENERATORS["gpt6_luna"], [row], tmp_path, ledger, provider=Provider()) == "completed"
    stored = read_rows(tmp_path / "answers_gpt6_luna.jsonl")[fixture.case_id]
    assert stored["answer_pass"] is True
    assert stored["calls"] == len(fixture.calls) + 1
    assert stored["prompt_tokens"] == 50 * stored["calls"]
