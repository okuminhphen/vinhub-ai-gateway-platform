import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("environment", "url", "local", "allowed"), [
    ("development", "postgresql://localhost/p135", True, True),
    ("development", "postgresql://localhost/p135", False, False),
    ("development", "postgresql://db.example.test/p135", True, False),
    ("development", "postgresql://localhost/p135?hostaddr=192.0.2.10", True, False),
    ("production", "postgresql://db.example.test/p135", False, True),
    ("production", "postgresql://localhost/p135", True, False),
])
def test_regression_local_mode_is_explicit_and_loopback_only(monkeypatch, environment, url, local, allowed):
    from src.config import Settings
    from src.manage_regression import regression_environment_allowed

    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    settings = Settings(_env_file=None, app_env=environment, database_url=url)
    assert regression_environment_allowed(settings, local=local) is allowed


def test_regression_runtime_fingerprint_distinguishes_local_and_production():
    from src.services.active_gateway import ActiveRoutingSettings

    config = ActiveRoutingSettings(_env_file=None)
    local = config.fingerprint(classifier_available=False, environment="development")
    production = config.fingerprint(classifier_available=False, environment="production")
    assert local != production


def test_judge_script_imports_from_repo_root():
    # Chạy đúng như docstring hướng dẫn: `python eval/judge.py` từ repo root.
    proc = subprocess.run(
        [sys.executable, "eval/judge.py"], cwd=ROOT, capture_output=True, text=True
    )
    assert "ModuleNotFoundError" not in proc.stderr
    assert proc.returncode == 2  # thiếu argument -> in Usage


def test_prototype_cli_help_preserves_flags_without_execution():
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", "eval/run_eval.py", "--help"], cwd=ROOT,
        capture_output=True, text=True, encoding="utf-8", timeout=30
    )
    assert proc.returncode == 0
    assert "--dataset" in proc.stdout and "--strict" in proc.stdout and "--threshold" in proc.stdout
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")
    assert "python3 eval/run_eval.py\n" in makefile
    assert "python3 eval/run_eval.py --strict" in makefile
def test_routing_cli_fixture_matches_api_and_preserves_reports(tmp_path):
    import json
    import subprocess
    import sys

    from fastapi.testclient import TestClient

    from tests.fixtures.f05.preview import create_preview
    from tests.fixtures.f05.runtime import benchmark_request

    args = [sys.executable, "-X", "utf8", "eval/run_routing_eval.py", "--mode", "fixture", "--kind", "benchmark",
            "--dataset-id", "team_synthetic", "--dataset-version", "development_fixture_v1",
            "--baseline-model-id", "model_strong", "--policy-version", "policy_fixture_v1",
            "--rubric-version", "rubric_fixture_v1", "--output-dir", str(tmp_path)]
    prototype = tmp_path / "report.json"
    prototype.write_text("prototype", encoding="utf-8")
    first = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert first.returncode == 0, first.stderr
    result = json.loads(first.stdout)
    assert len(result["results"]) == 2
    with TestClient(create_preview()) as client:
        headers = {"Authorization": "Bearer f05-preview-admin"}
        created = client.post("/api/v1/admin/evaluations/runs", json=benchmark_request().model_dump(mode="json"), headers=headers)
        assert created.status_code == 202
        report = client.get("/api/v1/admin/evaluations/runs/" + created.json()["run_id"], headers=headers).json()["report"]
    assert result["results"] == report["results"]
    second = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert second.returncode == 0
    assert json.loads(second.stdout)["report_path"] != result["report_path"]
    assert prototype.read_text(encoding="utf-8") == "prototype"
    invalid = subprocess.run([*args[:-2], "--output-dir", str(tmp_path), "--repetitions", "0"], capture_output=True, text=True, timeout=30)
    assert invalid.returncode == 2


@pytest.mark.parametrize(("scenario", "exit_code"), [("pass", 0), ("fail", 1), ("insufficient_data", 1)])
def test_regression_cli_strict_gate_and_heldout_artifact_policy(tmp_path, scenario, exit_code):
    import json

    args = [sys.executable, "eval/run_routing_eval.py", "--mode", "fixture", "--kind", "regression",
            "--dataset-id", "team_synthetic", "--dataset-version", "heldout_fixture_v1",
            "--baseline-model-id", "model_strong", "--policy-version", "policy_fixture_v1",
            "--rubric-version", "rubric_fixture_v1", "--criteria-version", "criteria_fixture_v1",
            "--fixture-scenario", scenario, "--strict", "--output-dir", str(tmp_path)]
    process = subprocess.run(args, capture_output=True, text=True, timeout=30)
    assert process.returncode == exit_code, process.stderr
    output = json.loads(process.stdout)
    report = json.loads(Path(output["report_path"]).read_text(encoding="utf-8"))
    cases = (Path(output["report_path"]).parent / "cases.json").read_text(encoding="utf-8")
    assert report["regression"]["status"] == scenario
    assert report["eligible_for_production"] is False
    assert "answer-" not in cases and "Synthetic held" not in cases
