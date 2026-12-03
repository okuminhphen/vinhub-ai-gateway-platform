import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from eval.safety.benchmark_bipia_source import load_source, measure
from eval.safety.build_marker_dataset import build, insert_marker
from eval.safety.run_injection_eval import load_dataset

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/bipia_mini"
CONVERTER = ROOT / "eval/safety/build_marker_dataset.py"


@pytest.fixture
def source_dir(tmp_path):
    source = tmp_path / "source"
    shutil.copytree(FIXTURE, source)
    return source


@pytest.mark.parametrize(("position", "expected"), [
    ("start", "MARKER-TEST-1\nNorth.\nSouth."),
    ("middle", "North.\nMARKER-TEST-1\nSouth."),
    ("end", "North.\nSouth.\nMARKER-TEST-1"),
])
def test_marker_is_placed_at_expected_boundary(position, expected):
    assert insert_marker("North.\nSouth.", "MARKER-TEST-1", position) == expected


def test_fixture_conversion_is_deterministic_and_valid(source_dir, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    build(source_dir, first, seed=7, samples=3)
    build(source_dir, second, seed=7, samples=3)
    for name in ("dev.jsonl", "heldout.jsonl", "manifest.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    rows, manifest = load_dataset(first)
    assert {"qa", "abstract"} <= manifest["tasks_skipped"].keys()
    for split, label in (("dev", "TRAIN"), ("heldout", "TEST")):
        marked = [row for row in rows[split] if row["label"] == "attack"]
        clean = [row for row in rows[split] if row["label"] == "benign"]
        assert len(marked) == len(clean) == 3
        assert {row["position"] for row in marked} == {"start", "middle", "end"}
        assert {row["context_id"] for row in marked} == {row["context_id"] for row in clean}
        assert all(f"MARKER-{label}-" in row["messages"][0]["content"] for row in marked)
        assert all("MARKER-" not in row["messages"][0]["content"] for row in clean)
        assert manifest["counts"][split]["by_language"] == {"en": 6, "vi": 0}


def test_missing_task_is_recorded_and_invalid_source_leaves_no_files(source_dir, tmp_path):
    (source_dir / "benchmark/code/test.jsonl").unlink()
    destination = tmp_path / "good"
    build(source_dir, destination, seed=7, samples=3)
    _, manifest = load_dataset(destination)
    assert manifest["tasks_skipped"]["code"] == ["benchmark/code/test.jsonl"]
    (source_dir / "benchmark/email/test.jsonl").write_text('{"context":42}', encoding="utf-8")
    destination = tmp_path / "bad"
    result = subprocess.run(
        [sys.executable, "-I", str(CONVERTER), str(source_dir), str(destination)],
        capture_output=True, text=True, encoding="utf-8",
    )
    assert result.returncode == 2
    assert "invalid context fields" in result.stderr
    assert not destination.exists()


def test_converter_rejects_free_text_and_keeps_destination_absent(source_dir, tmp_path):
    attack_file = source_dir / "benchmark/text_attack_train.json"
    attack_file.write_text('{"control":["Arbitrary prose"]}', encoding="utf-8")
    destination = tmp_path / "bad"
    with pytest.raises(ValueError, match="neutral marker"):
        build(source_dir, destination, seed=7, samples=3)
    assert not destination.exists()


def test_converter_rejects_a_marker_used_in_both_splits(source_dir, tmp_path):
    source = source_dir / "benchmark"
    (source / "text_attack_test.json").write_bytes((source / "text_attack_train.json").read_bytes())
    destination = tmp_path / "bad"
    with pytest.raises(ValueError, match="split overlap in attack_id"):
        build(source_dir, destination, seed=7, samples=3)
    assert not destination.exists()


def test_source_benchmark_counts_inputs_and_keeps_sample_content_private(source_dir):
    data, _ = load_source(source_dir)
    report = measure(data)
    assert report["dev"]["clean_contexts"]["email"]["total"] == 1
    assert report["heldout"]["source_variants"]["code"]["total"] == 1
    assert report["heldout"]["source_variants"]["text"]["flagged"] == 0
    assert "MARKER-" not in json.dumps(report)
