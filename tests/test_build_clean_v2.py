import json

from eval.build_clean_suite import sha256_bytes
from eval.build_clean_v2 import build_dataset
from tests.test_validate_dataset import case, write_jsonl


def test_build_keeps_first_lineage_and_reports_rejections(tmp_path):
    rows = [
        case("first", "describe network reachability"),
        case("variant", "explain invoice terms", lineage="first"),
        case("copy", "  DESCRIBE NETWORK reachability  "),
    ]
    manifest = build_dataset(rows, tmp_path)
    built = [json.loads(line) for line in (tmp_path / "dev.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["case_id"] for row in built] == ["first"]
    assert manifest["selection"]["team"]["excluded"] == {"duplicate_lineage": 1, "duplicate_prompt": 1}
    assert built[0]["input_hash"] == sha256_bytes(b"describe network reachability")
    assert manifest["new_dev_cases"] == 0


def test_build_caps_pilot_templates_and_preserves_tool_references(tmp_path):
    rows = [
        case("a_lookup", "lịch sử ticket vpn", source="routing_pilot_dev_tool", grading="tool",
             calls=[{"name": "lookup", "arguments": {"key": "vpn"}}], db="fixture/it/db.json"),
        case("b_lookup", "kiểm tra sự cố dns", source="routing_pilot_dev_tool", grading="tool",
             calls=[{"name": "lookup", "arguments": {"key": "dns"}}], db="fixture/it/db.json"),
        case("c_lookup", "lịch sử cấp thiết bị", source="routing_pilot_dev_tool", grading="tool",
             calls=[{"name": "lookup", "arguments": {"key": "device"}}], db="fixture/it/db.json"),
    ]
    manifest = build_dataset(rows, tmp_path)
    built = [json.loads(line) for line in (tmp_path / "dev.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["calls"] for row in built] == [row["calls"] for row in rows[:2]]
    assert [row["db"] for row in built] == ["fixture/it/db.json"] * 2
    assert manifest["templates"]["by_domain_template"] == {"it-helpdesk:lookup": 2}
    assert manifest["selection"]["routing_pilot_dev_tool"]["excluded"] == {"template_limit": 1}


def test_build_only_writes_aggregate_metadata_from_sealed_test(tmp_path, capsys):
    sealed = tmp_path / "private.jsonl"
    write_jsonl(sealed, [case("hidden-id-917", "hidden prompt-482", answer="hidden answer-284",
                              source="hidden-id-917")])
    out = tmp_path / "out"
    manifest = build_dataset([case("visible", "describe safe DNS")], out, sealed_test=sealed)
    assert manifest["test_sealed"]
    assert manifest["sha256"]["sealed_test"] == sha256_bytes(sealed.read_bytes())
    assert manifest["counts"]["test"]["by_domain_task_grading"] == {"it-helpdesk:reasoning:reference": 1}
    output = capsys.readouterr()
    assert {path.name for path in out.iterdir()} == {"dev.jsonl", "manifest.json"}
    public = output.out + output.err + "".join(path.read_text(encoding="utf-8") for path in out.iterdir())
    assert all(secret not in public for secret in ("hidden-id-917", "hidden prompt-482", "hidden answer-284", "private.jsonl"))
