import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from eval import heldout_operator as operator

SYNTHETIC_SHA = "b" * 64


@pytest.fixture
def operator_args(tmp_path, monkeypatch):
    main_repo = tmp_path / "main"
    worktree = main_repo / "worktree"
    (worktree / "data/family-best").mkdir(parents=True)
    (main_repo / ".env").write_text(
        "OPENAI_API_KEY=fixture-key\nDB_NAME=fixture\nDATABASE_URL=postgresql://localhost/${DB_NAME}\n",
        encoding="utf-8",
    )
    lock = {"schema": "fixture-lock", "judge_version": None}
    (worktree / "data/heldout-candidate.json").write_text(json.dumps(lock), encoding="utf-8")
    monkeypatch.chdir(worktree)
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "pilot_it_helpdesk,pilot_cskh")
    monkeypatch.setattr(operator, "candidate", lambda families: lock)
    monkeypatch.setattr(operator, "require_egress_app", lambda *args: None)
    return [
        "--main-repo", str(main_repo), "--sealed-path", str(tmp_path / "fixture-does-not-exist.jsonl"),
        "--expected-sha256", SYNTHETIC_SHA, "--budget-usd", "0.6",
    ]


def test_preflight_succeeds_with_a_nonexistent_external_path(operator_args, monkeypatch, capsys):
    path = Path(operator_args[3])
    assert not path.exists()
    monkeypatch.setattr(operator.subprocess, "run", lambda *args, **kwargs: pytest.fail("Runner was launched"))
    assert operator.main([*operator_args, "--preflight-only"]) == 0
    printed = capsys.readouterr().out
    assert "Preflight đạt" in printed and "fixture-key" not in printed and str(path) not in printed


@pytest.mark.parametrize(
    ("index", "value", "message"),
    [(3, "data/fixture.jsonl", "nằm ngoài repo"), (5, "no-digest", "64 ký tự"), (7, "0", "hữu hạn và dương"),
     (7, "NaN", "hữu hạn và dương"), (7, "abc", "phải là số USD")],
)
def test_preflight_rejects_invalid_run_arguments(operator_args, index, value, message, capsys):
    operator_args[index] = value
    assert operator.main([*operator_args, "--preflight-only"]) == 1
    assert message in capsys.readouterr().err


def test_preflight_rejects_an_existing_run(operator_args, capsys):
    (Path("eval/results/heldout-final") / SYNTHETIC_SHA).mkdir(parents=True)
    assert operator.main([*operator_args, "--preflight-only"]) == 1
    assert "đã có lượt" in capsys.readouterr().err


def test_preflight_rejects_changed_lock_and_inactive_pilot(operator_args, monkeypatch, capsys):
    lock_path = Path("data/heldout-candidate.json")
    original = lock_path.read_bytes()
    lock_path.write_text("{}", encoding="utf-8")
    assert operator.main([*operator_args, "--preflight-only"]) == 1
    assert "Khóa" in capsys.readouterr().err
    lock_path.write_bytes(original)

    def reject_second(app, settings, config):
        if app == "pilot_cskh":
            raise SystemExit("App nghiên cứu phải tồn tại và đang hoạt động")

    monkeypatch.setattr(operator, "require_egress_app", reject_second)
    assert operator.main([*operator_args, "--preflight-only"]) == 1
    assert "pilot_cskh" in capsys.readouterr().err


def test_launch_passes_budget_and_process_only_credentials(operator_args, monkeypatch, capsys):
    def runner(command, *, env, check):
        assert command[1:3] == ["-m", "eval.run_router_heldout_final"]
        assert command[command.index("--sealed-test") + 1] == operator_args[3]
        assert command[-4:] == ["--expected-sha256", SYNTHETIC_SHA, "--budget-usd", "0.6"]
        assert "--calibration" not in command
        assert env["OPENAI_API_KEY"] == "fixture-key"
        assert env["DATABASE_URL"] == "postgresql://localhost/fixture"
        assert env["F01_EXTERNAL_EGRESS_APP_IDS"] == "pilot_it_helpdesk,pilot_cskh"
        return SimpleNamespace(returncode=7)

    monkeypatch.setenv("OPENAI_API_KEY", "inherited-value")
    monkeypatch.setattr(operator.subprocess, "run", runner)
    assert operator.main(operator_args) == 7
    printed = capsys.readouterr().out
    assert "report.json" in printed and "publish --sha256" in printed
    assert "fixture-key" not in printed and "inherited-value" not in printed
