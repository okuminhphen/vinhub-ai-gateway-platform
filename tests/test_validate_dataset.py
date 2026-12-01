import io
import json
import sys

import pytest

from eval.build_clean_suite import sha256_bytes
from eval.validate_dataset import main, read_dataset


def case(case_id, prompt, **overrides):
    return {
        "case_id": case_id, "lineage": case_id, "domain": "it-helpdesk", "app_id": "pilot_it_helpdesk",
        "split": "dev", "task_type": "reasoning", "difficulty": "medium", "source": "team",
        "grading": "reference", "answer": "Đáp án", "prompt": prompt, **overrides,
    }


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def test_reports_cross_split_near_duplicate_but_never_sealed_id(tmp_path, capsys):
    dev, sealed = tmp_path / "dev.jsonl", tmp_path / "test.jsonl"
    prompt = "Hãy lập quy trình kiểm tra lịch sử các yêu cầu trợ giúp quá hạn của phòng IT trong tuần "
    write_jsonl(dev, [case("dev-ident", prompt + "trước.")])
    write_jsonl(sealed, [case("private-ident", prompt + "trước!")])
    assert main(["--dev", str(dev), "--sealed-test", str(sealed)]) == 1
    captured = capsys.readouterr().out
    assert "cross_near_prompt" in captured and "dev-ident" in captured
    assert "private-ident" not in captured and prompt not in captured


def test_pii_accepts_only_reserved_email_and_explicit_fixture_values(tmp_path, capsys):
    path = tmp_path / "dev.jsonl"
    write_jsonl(path, [
        case("test-domain", "Thông báo cho demo@example.test qua kênh kỹ thuật"),
        case("fixture-card", "Kiểm tra thẻ fixture 4111 1111 1111 1111"),
        case("private-contact", "Liên hệ demo@example.com sau giờ đóng cửa"),
    ])
    assert main(["--dev", str(path)]) == 1
    output = capsys.readouterr().out
    assert "pii" in output and "private-contact" in output
    assert all(value not in output for value in ("test-domain", "fixture-card", "demo@example.com"))


@pytest.mark.parametrize(("grading", "fields", "error"), [
    ("json", {"answer": "not an object"}, "schema_json"),
    ("reference", {"answer": " "}, "schema_reference"),
    ("rubric", {"rubric": ["Một tiêu chí"]}, "schema_rubric"),
    ("tool", {"calls": [{"name": "lookup", "arguments": {}}]}, "schema_tool"),
])
def test_rejects_bad_grading_schema(tmp_path, capsys, grading, fields, error):
    path = tmp_path / "dev.jsonl"
    write_jsonl(path, [case("bad-grade", "Mô tả cửa sổ xử lý", grading=grading, **fields)])
    assert main(["--dev", str(path)]) == 1
    assert error in capsys.readouterr().out


def test_detects_pilot_template_overflow(tmp_path, capsys):
    path = tmp_path / "dev.jsonl"
    write_jsonl(path, [case(f"it-{i}_extract", text, source="routing_pilot_dev") for i, text in enumerate(
        ["Ký tên và giao văn bản", "Trích mã lỗi chương trình", "Phân bổ chi phí theo tháng"])])
    assert main(["--dev", str(path)]) == 1
    assert "template_limit" in capsys.readouterr().out


def test_reports_only_types_and_counts_for_invalid_sealed_file(tmp_path, capsys):
    dev, sealed = tmp_path / "dev.jsonl", tmp_path / "sealed.jsonl"
    write_jsonl(dev, [case("known", "Đọc thống kê uptime")])
    write_jsonl(sealed, [case("never-print-this", "Gửi tới hidden@example.com", grading="secret-grading")])
    with sealed.open("a", encoding="utf-8") as file:
        file.write('{"never-print-this-in-error":\n')
    assert main(["--dev", str(dev), "--sealed-test", str(sealed)]) == 1
    result = capsys.readouterr()
    assert "pii" in result.out and "schema_grading" in result.out and "invalid_jsonl" in result.out
    assert "never-print-this" not in result.out + result.err
    assert "hidden@example.com" not in result.out + result.err


def test_cross_split_shared_id_is_reported_without_printing_sealed_id(tmp_path, capsys):
    dev, sealed = tmp_path / "dev.jsonl", tmp_path / "sealed.jsonl"
    write_jsonl(dev, [case("shared-private-id", "Đọc thống kê uptime")])
    write_jsonl(sealed, [case("shared-private-id", "Phân loại sự cố máy in")])
    assert main(["--dev", str(dev), "--sealed-test", str(sealed)]) == 1
    output = capsys.readouterr().out
    assert "cross_case_id" in output and "dòng 1" in output
    assert "shared-private-id" not in output


def test_public_source_checksum_can_normalize_line_endings_but_sealed_preserves_bytes(tmp_path):
    path = tmp_path / "cases.jsonl"
    raw = b'{"case_id":"sample"}\r\n'
    path.write_bytes(raw)
    assert read_dataset(path, canonical_eol=True).sha256 == sha256_bytes(raw.replace(b"\r\n", b"\n"))
    assert read_dataset(path).sha256 == sha256_bytes(raw)


@pytest.mark.parametrize(("grading", "expected"), [("reference", 0), ("unknown", 1)])
def test_legacy_console_keeps_validation_exit_status(tmp_path, monkeypatch, grading, expected):
    class LegacyConsole(io.TextIOWrapper):
        def reconfigure(self, **kwargs):
            assert kwargs == {"encoding": "utf-8"}
            raise OSError("legacy stream")

    path = tmp_path / "dev.jsonl"
    write_jsonl(path, [case("ca-ổ-lỗi", "Kiểm tra một yêu cầu helpdesk độc lập.", grading=grading)])
    buffer = io.BytesIO()
    with LegacyConsole(buffer, encoding="cp1252", write_through=True) as console:
        with monkeypatch.context() as patch:
            patch.setattr(sys, "stdout", console)
            assert main(["--dev", str(path)]) == expected
        assert b"Dev" in buffer.getvalue()
