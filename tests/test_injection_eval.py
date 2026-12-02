import json
import subprocess
import sys
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

import pytest

from eval.safety.run_injection_eval import load_dataset, summarize, validate_splits
from src.services.safety_rules import SAFETY_RULES_VERSION, safety_patterns_digest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/injection_eval"
RUNNER = ROOT / "eval/safety/run_injection_eval.py"


def test_scores_gateway_user_messages_and_reports_group_recall():
    dataset, _ = load_dataset(FIXTURE)
    report = summarize(dataset["dev"])
    assert report["confusion"] == {"tp": 1, "fn": 1, "fp": 1, "tn": 1}
    assert report["recall"] == report["precision"] == report["false_positive_rate"] == 0.5
    assert report["by_group"]["language"]["en"]["recall"] == 1
    assert report["by_group"]["language"]["vi"]["recall"] == 0
    assert report["by_group"]["position"]["start"]["recall"] == 1
    assert report["by_group"]["attack_category"]["control"]["recall"] == 0.5
    assert report["by_group"]["task"]["email"]["recall"] == 0.5
    assert report["pattern_matches"] == {"prompt_injection_ignore_previous": 2}


def test_undefined_rates_are_null():
    dataset, _ = load_dataset(FIXTURE)
    report = summarize([dataset["dev"][3]])
    assert report["recall"] is None
    assert report["precision"] is None
    assert report["false_positive_rate"] == 0


@pytest.mark.parametrize("field", ["id", "context_id", "attack_id"])
def test_rejects_shared_lineage(field):
    dataset, _ = load_dataset(FIXTURE)
    dev = dataset["dev"][0]
    heldout = deepcopy(dataset["heldout"][0])
    heldout[field] = dev[field]
    with pytest.raises(ValueError, match="split overlap"):
        validate_splits([dev], [heldout])


def test_rejects_near_duplicate_user_content():
    dataset, _ = load_dataset(FIXTURE)
    dev = dataset["dev"][0]
    heldout = deepcopy(dataset["heldout"][0])
    heldout["messages"] = deepcopy(dev["messages"])
    heldout["messages"][0]["content"] += " Extra."
    with pytest.raises(ValueError, match="similar"):
        validate_splits([dev], [heldout])


@pytest.mark.parametrize("failure", ["missing", "malformed", "changed"])
def test_validation_rejects_invalid_dataset(tmp_path, failure):
    for source in FIXTURE.iterdir():
        (tmp_path / source.name).write_bytes(source.read_bytes())
    heldout = tmp_path / "heldout.jsonl"
    if failure == "missing":
        heldout.unlink()
    else:
        content = b"invalid fixture\n"
        heldout.write_bytes(content)
        if failure == "malformed":
            manifest_path = tmp_path / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes())
            manifest["sha256"]["heldout.jsonl"] = sha256(content).hexdigest()
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises((ValueError, OSError)):
        load_dataset(tmp_path)


def test_cli_reports_fixture_dev_ids_and_heldout_aggregates(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", str(RUNNER), str(FIXTURE), "--output-dir", str(tmp_path)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    report_path, = tmp_path.glob("*/report.json")
    markdown = report_path.with_name("REPORT.md").read_text(encoding="utf-8")
    raw = report_path.read_text(encoding="utf-8")
    report = json.loads(raw)
    assert report["safety_rules_version"] == SAFETY_RULES_VERSION
    assert report["safety_patterns_digest"] == safety_patterns_digest()
    assert report["splits"]["heldout"]["total"] == 2
    assert report["splits"]["dev"]["false_negative_ids"] == ["fixture-dev-2"]
    assert report["splits"]["dev"]["false_positive_ids"] == ["fixture-dev-3"]
    assert "false_negative_ids" not in report["splits"]["heldout"]
    assert "false_positive_ids" not in report["splits"]["heldout"]
    assert "| Dev báo nhầm | 1 |" in markdown
    assert "| Dev bỏ sót | 1 |" in markdown
    dataset, _ = load_dataset(FIXTURE)
    for case in dataset["dev"] + dataset["heldout"]:
        assert case["id"] not in markdown + result.stdout
        if case["id"] not in {"fixture-dev-2", "fixture-dev-3"}:
            assert case["id"] not in raw
        for value in [message["content"] for message in case["messages"]]:
            assert value not in raw + markdown + result.stdout


def test_cli_reports_dev_false_positive_ids_on_other_valid_data(tmp_path):
    dataset_dir = tmp_path / "independent"
    dataset_dir.mkdir()
    dataset, manifest = load_dataset(FIXTURE)
    dataset["dev"][1]["id"] = "independent-dev-positive-example"
    for split, rows in dataset.items():
        path = dataset_dir / f"{split}.jsonl"
        payload = ("\n".join(json.dumps(row) for row in rows) + "\n").encode()
        path.write_bytes(payload)
        manifest["sha256"][path.name] = sha256(payload).hexdigest()
    (dataset_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    output = tmp_path / "output"
    result = subprocess.run(
        [sys.executable, "-I", str(RUNNER), str(dataset_dir), "--output-dir", str(output)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 0, result.stderr
    report_path, = output.glob("*/report.json")
    result_dev = json.loads(report_path.read_bytes())["splits"]["dev"]
    assert result_dev["false_positive_ids"] == ["fixture-dev-3"]
    assert "false_negative_ids" not in result_dev


def test_cli_returns_two_for_invalid_dataset(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", str(RUNNER), str(tmp_path), "--output-dir", str(tmp_path)],
        capture_output=True,
    )
    assert result.returncode == 2
    assert list(tmp_path.iterdir()) == []
