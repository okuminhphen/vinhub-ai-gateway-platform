import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from eval.guarded import BudgetExceededError, BudgetLedger
from eval.outcomes import read_rows
from eval.pilot_data import Pilot
from eval.run_clean_benchmark import (
    GENERATORS,
    build_generator_arms,
    generator_diagnostics,
    judge_dev_arms,
    main,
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


@pytest.mark.parametrize("save_responses", [False, True])
async def test_dev_tool_through_f01_keeps_verdict_and_adds_usage(tmp_path, monkeypatch, save_responses):
    monkeypatch.chdir(tmp_path)
    directory = tmp_path / "data" / "matrix"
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
        "grading": "tool", "split": "dev", "db": "eval/datasets/routing_pilot/it-helpdesk/db.json",
        "prompt": fixture.prompt, "answer": fixture.answer, "calls": fixture.calls,
        "difficulty": fixture.difficulty, "task_type": fixture.task_type,
    }
    ledger = BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal(".1"))
    assert await run_generator_arm(
        GENERATORS["gpt6_luna"], [row], directory, ledger, provider=Provider(), save_dev_responses=save_responses,
    ) == "completed"
    stored = read_rows(directory / "answers_gpt6_luna.jsonl")[fixture.case_id]
    assert stored["answer_pass"] is True
    assert stored["calls"] == len(fixture.calls) + 1
    assert stored["prompt_tokens"] == 50 * stored["calls"]
    if save_responses:
        assert json.loads(stored["dev_response"]) == fixture.answer
    else:
        assert "dev_response" not in stored


@pytest.mark.parametrize("legacy_judge_charge", [Decimal("0"), Decimal("0.4")])
async def test_dev_judge_caps_total_across_generators(tmp_path, monkeypatch, legacy_judge_charge):
    keys = ("gemini_flash_lite", "gpt54_mini")
    for key in keys:
        directory = tmp_path / key
        directory.mkdir()
        (directory / f"answers_{key}.jsonl").write_text("{}\n", encoding="utf-8")
        ledger = BudgetLedger(directory / "budget_ledger.jsonl", Decimal("0.9"))
        generation = ledger.reserve(Decimal("0.2"), kind="generator")
        ledger.settle(generation, Decimal("0.2"))
        if key == keys[0] and legacy_judge_charge:
            ledger.reserve(legacy_judge_charge, kind="judge")

    attempted = []

    async def fake_judge(cases, out, ledger, *, arm_keys):
        try:
            call = ledger.reserve(Decimal("0.65"), kind="judge")
        except BudgetExceededError:
            return "budget_stopped"
        attempted.append(arm_keys[0])
        ledger.settle(call, Decimal("0.65"))
        return "completed"

    monkeypatch.setattr("eval.run_clean_benchmark.run_judge", fake_judge)
    args = SimpleNamespace(generators=keys, output_dir=tmp_path, budget_usd=Decimal("1.20"))
    assert await judge_dev_arms(args, []) == 1
    assert attempted == [keys[0]]
    ledger = BudgetLedger(tmp_path / "judge" / "budget_ledger.jsonl", Decimal("1.20") - legacy_judge_charge)
    assert ledger.totals()["settled_usd"] == Decimal("0.65")


@pytest.mark.parametrize(("split", "directory", "accepted"), [
    ("dev", "data/results", True), ("heldout", "data/results", False), ("dev", "tracked/results", False),
])
async def test_capture_text_requires_dev_in_local_data(tmp_path, monkeypatch, split, directory, accepted):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk")
    case = {"case_id": "text", "split": split, "app_id": "pilot_it_helpdesk", "grading": "reference",
            "prompt": "Hãy trả lời", "answer": "expected"}
    calls = []

    class Provider:
        async def invoke(self, model, payload):
            calls.append(model)
            return ProviderCompletion("response with user@example.test")

    ledger = BudgetLedger(Path("budget_ledger.jsonl"), Decimal("0.10"))
    run = run_generator_arm(GENERATORS["gpt6_luna"], [case], Path(directory), ledger, provider=Provider(),
                            save_dev_responses=True)
    if not accepted:
        with pytest.raises(ValueError, match="tập dev"):
            await run
        assert not calls
        return
    assert await run == "completed"
    row = read_rows(Path(directory) / "answers_gpt6_luna.jsonl")["text"]
    assert row["answer_pass"] is False
    assert row["dev_response"] == "response with [EMAIL]"


async def test_supplemental_judge_has_separate_shared_ledger(tmp_path, monkeypatch):
    keys = ("gpt54_mini", "gpt6_luna")
    for key in keys:
        folder = tmp_path / key
        folder.mkdir()
        (folder / f"answers_{key}.jsonl").write_text("{}\n", encoding="utf-8")
    base_path = tmp_path / "judge" / "budget_ledger.jsonl"
    base = BudgetLedger(base_path, Decimal("1.20"))
    base.reserve(Decimal("1.19"), kind="judge")
    calls = []

    async def fake_judge(cases, directory, ledger, *, arm_keys):
        try:
            ledger.reserve(Decimal("0.40"), kind="judge")
        except BudgetExceededError:
            return "budget_stopped"
        calls.append(arm_keys[0])
        return "completed"

    monkeypatch.setattr("eval.run_clean_benchmark.run_judge", fake_judge)
    args = SimpleNamespace(output_dir=tmp_path, generators=keys, budget_usd=Decimal("0.60"), supplemental_judge=True)
    assert await judge_dev_arms(args, []) == 1
    assert calls == [keys[0]]
    assert base.totals()["pending_usd"] == Decimal("1.19")
    supplemental = BudgetLedger(tmp_path / "judge-supplement" / "budget_ledger.jsonl", Decimal("0.60"))
    assert supplemental.totals()["pending_usd"] == Decimal("0.40")


def test_supplemental_judge_rejects_budget_above_sixty_cents(capsys):
    with pytest.raises(SystemExit) as failure:
        main(["judge", "--supplemental-judge", "--generators", "gpt54_mini", "--budget-usd", "0.61"])
    assert failure.value.code == 2
    assert "0,60 USD" in capsys.readouterr().err
