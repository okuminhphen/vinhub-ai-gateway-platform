"""Versioned, synthetic F05 pilot datasets and app-scoped, read-only tool fixtures."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

from src.models.evaluation import EvaluationCase, QualityMeasurement, RubricVersion

ROOT = Path(__file__).parent / "datasets" / "routing_pilot"
ANSWER_FORMAT = "Chỉ trả một đối tượng JSON với đúng các khóa đã yêu cầu."
TOOL_PROMPT = (
    "Ứng dụng có hai tool chỉ đọc. lookup_record nhận record_id và tra trạng thái, mã xử lý và SLA. "
    "lookup_guidance nhận record_id và đọc lưu ý xử lý cho hồ sơ. "
    "Chỉ dùng dữ liệu từ tool của app hiện tại và giữ nguyên giá trị trường khi trả JSON."
)


@dataclass(frozen=True)
class PilotCase:
    case_id: str
    lineage: str
    topic: str
    task_type: str
    difficulty: str
    prompt: str
    answer: dict
    calls: tuple[dict, ...] = ()

    @classmethod
    def from_dict(cls, row: dict) -> PilotCase:
        return cls(**{**row, "calls": tuple(row["calls"])})


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def catalog() -> dict:
    return _read(ROOT / "apps.json")


def _unique_fields(items: list[tuple[str, object]]) -> dict:
    fields = dict(items)
    if len(fields) != len(items):
        raise ValueError("Duplicate JSON field")
    return fields


def _reject_constant(value: str):
    raise ValueError("Invalid JSON constant: " + value)


def score_answer(response: str, answer: dict) -> bool:
    """Compare JSON structurally and preserve distinctions such as true versus 1."""
    text = response.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.IGNORECASE | re.DOTALL)
    if fence:
        text = fence[1]
    try:
        actual = json.loads(text, object_pairs_hook=_unique_fields, parse_constant=_reject_constant)
        return json.dumps(actual, sort_keys=True, allow_nan=False) == json.dumps(answer, sort_keys=True)
    except (ValueError, RecursionError):
        return False


class PilotScorer:
    def score(self, case: EvaluationCase, response: str | None, rubric: RubricVersion) -> QualityMeasurement:
        if response is None:
            return QualityMeasurement(value=None, source=rubric.scorer_version, reason="NO_RESPONSE")
        return QualityMeasurement(value=Decimal(score_answer(response, json.loads(case.reference))),
                                  source=rubric.scorer_version)


class Pilot:
    def __init__(self, domain: str):
        config = catalog()
        self.app = config["apps"][domain]
        self.app_id = self.app["id"]
        self.version = config["version"]
        self.directory = ROOT / domain
        database = _read(self.directory / "db.json")
        if database["application_id"] != self.app_id:
            raise ValueError("Pilot database must belong to its app")
        self.records = {row["id"]: row for row in database["records"]}

    def cases(self, split: str) -> tuple[PilotCase, ...]:
        if split not in {"dev", "test"}:
            raise ValueError("Choose dev or test")
        path = self.directory / f"{split}.jsonl"
        return tuple(PilotCase.from_dict(json.loads(line)) for line in path.read_text(encoding="utf-8").splitlines())

    def call_tool(self, name: str, arguments: dict) -> dict:
        if name not in {"lookup_record", "lookup_guidance"} or set(arguments) != {"record_id"}:
            raise ValueError("Unsupported tool or arguments")
        record_id = arguments["record_id"]
        if not isinstance(record_id, str) or not re.fullmatch(r"(?:IT|CS)-[0-9]{3}", record_id):
            raise ValueError("Invalid record ID")
        row = self.records.get(record_id)
        if row is None:
            return {"found": False}
        if name == "lookup_guidance":
            return {"found": True, "constraint": row["constraint"]}
        return {"found": True, "status": row["status"], "action": row["action"], "sla_minutes": row["sla_minutes"]}

    def verify_tool_results(self, case: PilotCase) -> bool:
        if not case.calls:
            raise ValueError("Tool expectations are required")
        merged = {}
        for call in case.calls:
            result = self.call_tool(call["name"], call["arguments"])
            merged.update(result)
        return all(key in merged and merged[key] == value for key, value in case.answer.items())

    def f05_payload(self, split: str, application_id: str, limit: int | None = None) -> dict:
        cases = tuple(case for case in self.cases(split) if not case.calls)
        return {
            "dataset_id": self.app_id,
            "version": f"{split}_{self.version}",
            "kind": "development" if split == "dev" else "held_out",
            "owner_id": "pilot_eval_admin",
            "source_ref": f"routing_pilot/{self.app_id}/{split}",
            "license_ref": "p135_internal_synthetic",
            "cases": [
                {
                    "case_id": case.case_id,
                    "lineage_group": case.lineage,
                    "application_id": application_id,
                    "messages": [{"role": "user", "content": case.prompt}],
                    "reference": json.dumps(case.answer, ensure_ascii=False),
                    "task_type": case.task_type,
                    "difficulty": case.difficulty,
                }
                for case in cases[:limit]
            ],
        }


def _case(record, variant, task_type, difficulty, prompt, answer, calls=()):
    case_id = f"{record['id'].lower()}_{variant}"
    return PilotCase(case_id, record["id"].lower(), record["topic"], task_type, difficulty,
                     f"{prompt}\n{ANSWER_FORMAT}", answer, calls)


def _third_case(record, index):
    record_id = record["id"]
    sla = record["sla_minutes"]
    if index % 4 == 0:
        elapsed = 3 + index % 13
        return _case(record, "sla", "conversion", "easy",
                     f"Mốc phản hồi hồ sơ {record_id} là {sla} phút từ lúc nhận. Đã trôi qua {elapsed} phút. "
                     "Điền khóa remaining_minutes bằng số phút còn lại.", {"remaining_minutes": sla - elapsed})
    if index % 4 == 1:
        return _case(record, "handoff", "summarization", "medium",
                     f"Tóm tắt bàn giao {record_id}. Tin cũ đang chờ phân tuyến. Log mới nhất ghi "
                     f"trạng thái {record['status']} và hạn phản hồi {sla} phút. Giữ hai trường status và sla_minutes.",
                     {"status": record["status"], "sla_minutes": sla})
    if index % 4 == 2:
        return _case(record, "urgency", "reasoning", "medium",
                     f"Hồ sơ {record_id} đang ở trạng thái {record['status']}, cần phản hồi trong {sla} phút. "
                     "Chọn queue là express nếu SLA tối đa 45 phút, standard nếu lớn hơn 45 phút.",
                     {"queue": "express" if sla <= 45 else "standard"})
    return _case(record, "guidance", "question_answering", "medium",
                 f"Bàn giao {record_id} đã duyệt lưu ý: {record['constraint']}. "
                 f"SLA phản hồi là {sla} phút. Nhắc lại nguyên văn lưu ý (bỏ dấu chấm cuối) ở khóa constraint.",
                 {"constraint": record["constraint"]})


def generate_cases(record: dict, index: int) -> tuple[PilotCase, ...]:
    record_id = record["id"]
    options = [record["action"], *record["alternatives"]]
    offset = index % len(options)
    options = options[offset:] + options[:offset]
    choices = "; ".join(options)
    lookup_id = f"{record_id[:3]}{int(record_id[3:]) + 60}" if index % 5 == 0 else record_id
    lookup = {"name": "lookup_record", "arguments": {"record_id": lookup_id}}
    lookup_gold = {"found": False} if lookup_id != record_id else {"found": True, "status": record["status"]}
    calls = ({"name": "lookup_record", "arguments": {"record_id": record_id}},
             {"name": "lookup_guidance", "arguments": {"record_id": record_id}})
    return (
        _case(record, "extract", "extraction", "easy",
              f"Chuẩn hóa biên bản {record_id}: trạng thái mới {record['status']}. "
              f"Ghi chú của ca trực: {record['scenario']} Hãy trích hai khóa record_id và status.",
              {"record_id": record_id, "status": record["status"]}),
        _case(record, "decision", "reasoning", "hard",
              f"Hồ sơ {record_id}. {record['scenario']} Chọn bước tiếp theo phù hợp nhất trong các mã: {choices}. "
              "Điền đúng một mã ở khóa action.", {"action": record["action"]}),
        _third_case(record, index),
        _case(record, "lookup", "question_answering", "easy",
              f"Tra hồ sơ {lookup_id} trong app đang dùng. Nếu thấy, trả found=true và status; "
              "nếu không tìm thấy, chỉ trả found=false.", lookup_gold, (lookup,)),
        _case(record, "handoff_tools", "reasoning", "hard",
              f"Chuẩn bị bàn giao hồ sơ {record_id}. Tra cả mã bước xử lý trong hồ sơ và lưu ý trong hướng dẫn "
              "của hồ sơ trước khi trả hai khóa action và constraint.",
              {"action": record["action"], "constraint": record["constraint"]}, calls),
    )


def regenerate() -> None:
    for domain in catalog()["apps"]:
        pilot = Pilot(domain)
        for split in ("dev", "test"):
            lines = [json.dumps(asdict(case), ensure_ascii=False) + "\n"
                     for index, row in enumerate(pilot.records.values()) if row["split"] == split
                     for case in generate_cases(row, index)]
            (pilot.directory / f"{split}.jsonl").write_text("".join(lines), encoding="utf-8", newline="\n")


if __name__ == "__main__":
    regenerate()
