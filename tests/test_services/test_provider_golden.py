"""Mẫu request gửi từng hãng phải khớp code hiện tại, vì Gateway Go lấy chúng làm chuẩn (FR-013-13)."""

import json
import subprocess
import sys

import pytest

from scripts.export_provider_golden import MODELS, OUTPUT, cases_for, outdated


def test_samples_match_the_current_code() -> None:
    """Chạy ở tiến trình riêng: script chặn mạng và đổi địa chỉ hãng, cả hai đều không gỡ được."""
    result = subprocess.run(
        [sys.executable, "-m", "scripts.export_provider_golden", "--check"],
        capture_output=True, encoding="utf-8", timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr[-2000:]


@pytest.mark.parametrize("vendor", MODELS)
def test_every_case_is_recorded_without_a_key(vendor: str) -> None:
    text = (OUTPUT / f"{vendor}.json").read_text(encoding="utf-8")

    assert "synthetic-key" not in text
    assert [(row["model"], row["case"]) for row in json.loads(text)] == [
        (model, case) for model in MODELS[vendor] for case in cases_for(vendor)
    ]


def test_changed_and_extra_samples_are_reported() -> None:
    files = {path.name: path.read_text(encoding="utf-8") for path in OUTPUT.glob("*.json")}
    assert outdated(files) == []

    files["openai.json"] += " "
    del files["gemini.json"]

    assert outdated(files) == ["gemini.json", "openai.json"]
