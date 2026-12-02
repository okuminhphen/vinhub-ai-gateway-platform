"""Cấu hình judge rubric có dẫn chứng, dùng chung giữa dev và Router v2."""

import json
import re
import unicodedata
from pathlib import Path

from eval.reference_scoring import _plain

JUDGE_V2 = "v2"
EVIDENCE_VERSIONS = ("v2", "v2b", "v3a")
JUDGE_VERSIONS = ("v1", *EVIDENCE_VERSIONS, "v3b")
_OPTIONAL_EVIDENCE = re.compile(
    r"^(?:không|tránh|without|avoid|no|not)\b|"
    r"(?:câu chữ|ngắn gọn|giọng điệu|giọng văn|chính tả|nhất quán|mạch lạc|"
    r"concise|clarity|tone|spelling|coherent)"
)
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
    if version not in EVIDENCE_VERSIONS:
        raise ValueError("Phiên bản judge v2 không hợp lệ")
    return (Path(__file__).resolve().parents[1] / "prompts" / f"prompt_eval_judge_{version}.md").read_text(
        encoding="utf-8"
    ).strip()


def _normalized_quote(text: str) -> str:
    text = _plain(text)
    left, right = 0, len(text)
    while left < right and unicodedata.category(text[left]).startswith("P"):
        left += 1
    while right > left and unicodedata.category(text[right - 1]).startswith("P"):
        right -= 1
    return text[left:right].strip()


def evidence_flags(
    content: str, response: str, count: int, *, version: str = JUDGE_V2, criteria_text: list[str] | None = None,
) -> list[bool]:
    criteria = json.loads(content)["criteria"]
    if not isinstance(criteria, list) or len(criteria) != count:
        raise ValueError("Sai số tiêu chí judge")
    if version == "v3a" and (criteria_text is None or len(criteria_text) != count):
        raise ValueError("Cần nội dung tiêu chí cho judge v3a")
    normalize = _normalized_quote if version == "v3a" else lambda text: " ".join(text.split())
    source = normalize(response)
    flags = []
    for index, item in enumerate(criteria):
        if type(item["passed"]) is not bool or not isinstance(item["evidence"], str):
            raise ValueError("Sai schema dẫn chứng judge")
        evidence = normalize(item["evidence"])
        optional = version == "v3a" and _OPTIONAL_EVIDENCE.search(_plain(criteria_text[index])) is not None
        flags.append(item["passed"] and (optional or (bool(evidence) and evidence in source)))
    return flags
