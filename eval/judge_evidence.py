"""Cấu hình judge rubric có dẫn chứng, dùng chung giữa dev và Router v2."""

import json
from pathlib import Path

JUDGE_V2 = "v2"
JUDGE_V2_MAX_TOKENS = 512
JUDGE_V2_SCHEMA = {
    "type": "object",
    "properties": {"criteria": {"type": "array", "items": {
        "type": "object",
        "properties": {"passed": {"type": "boolean"}, "evidence": {"type": "string"}},
        "required": ["passed", "evidence"],
        "additionalProperties": False,
    }}},
    "required": ["criteria"],
    "additionalProperties": False,
}


def evidence_prompt(version: str = JUDGE_V2) -> str:
    if version not in ("v2", "v2b"):
        raise ValueError("Phiên bản judge v2 không hợp lệ")
    return (Path(__file__).resolve().parents[1] / "prompts" / f"prompt_eval_judge_{version}.md").read_text(
        encoding="utf-8"
    ).strip()


def evidence_flags(content: str, response: str, count: int) -> list[bool]:
    criteria = json.loads(content)["criteria"]
    if not isinstance(criteria, list) or len(criteria) != count:
        raise ValueError("Sai số tiêu chí judge")
    source = " ".join(response.split())
    flags = []
    for item in criteria:
        if type(item["passed"]) is not bool or not isinstance(item["evidence"], str):
            raise ValueError("Sai schema dẫn chứng judge")
        evidence = " ".join(item["evidence"].split())
        flags.append(item["passed"] and bool(evidence) and evidence in source)
    return flags
