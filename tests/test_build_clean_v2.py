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


def test_build_keeps_tool_variants_in_their_own_lineages_and_exempts_historical_templates(tmp_path):
    rows = [
        case(f"{key}_lookup", "Đọc trạng thái và lịch sử xử lý của hồ sơ hỗ trợ nội bộ mã " + key,
             source="routing_pilot_dev_tool", grading="tool", lineage=key,
             calls=[{"name": "lookup", "arguments": {"key": key}}],
             db="eval/datasets/routing_pilot/it-helpdesk/db.json")
        for key in ("vpn", "dns", "device")
    ]
    rows += [case(f"{key}_text", prompt, source="clean_v1_dev", lineage=key, pilot_template="lookup")
             for key, prompt in (("vpn", "Mô tả đường dây điện"), ("dns", "Kiểm thời hạn hợp đồng"),
                                 ("device", "Tóm tắt lịch nghỉ lễ"))]
    manifest = build_dataset(rows, tmp_path)
    built = [json.loads(line) for line in (tmp_path / "dev.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["calls"] for row in built[:3]] == [row["calls"] for row in rows[:3]]
    assert manifest["pilot_tool_cases"]["it-helpdesk"] == 3
    assert manifest["templates"]["by_domain_template"] == {"it-helpdesk:lookup": 6}
    assert not manifest["templates"]["capped_by_domain_template"]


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
