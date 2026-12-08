"""Nền chung cho các bộ chấm: kiểu dữ liệu, lớp lỗi, chuẩn hóa chuỗi, làm phẳng bản ghi.

Bản ghi benchmark (data/train/requests.jsonl, data/test/requests.jsonl) lồng nhau:
    {"id", "split", "request": {"model", "messages", "tools"?}, "meta", "eval": {...}, "provenance": {...}}
Các bộ chấm được port từ project cũ làm việc với bản ghi PHẲNG (rec["grading"], rec["answer"], ...),
nên `flatten_record` chuyển bản ghi mới sang dạng phẳng + grading_metadata.
"""
from __future__ import annotations

import copy
import itertools
import json
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

# Kiểu của hàm giám khảo do người gọi cung cấp: nhận (system_prompt, user_prompt) -> văn bản trả lời của giám khảo.
JudgeFn = Callable[[str, str], str]

GRADING_KINDS = ("exact_match", "mcq", "json_schema", "ifeval", "sql_exec", "code_tests", "tool_call", "llm_judge")


class GraderError(Exception):
    """Lỗi chung của bộ chấm."""


class GraderUnavailable(GraderError):
    """Bộ chấm không chạy được trong môi trường hiện tại (thiếu DB SQLite, thiếu Docker...).

    Khác với "trượt": người gọi phải xử lý riêng (bỏ qua câu, chạy nơi khác), không được coi là False.
    """


@dataclass
class GradeResult:
    """Kết quả chấm một câu trả lời.

    passed : True / False, hoặc None khi chưa kết luận được (cần giám khảo mà không có judge_fn).
    kind   : loại chấm (eval.grading).
    detail : thông tin phụ để soát lỗi (không ghi vào bản ghi dữ liệu).
    """

    passed: bool | None
    kind: str
    detail: dict = field(default_factory=dict)

    def __bool__(self) -> bool:  # cho phép `if grade(...)` như bản cũ
        return bool(self.passed)


@dataclass
class JudgeRequest:
    """Một lượt hỏi giám khảo đã dựng xong prompt, chờ người gọi nối API."""

    system: str
    user: str
    record_id: str
    grading: str
    judges: list[str] = field(default_factory=list)  # danh sách api_model giám khảo theo thứ tự ưu tiên


# ---------------------------------------------------------------- chuẩn hóa chuỗi
_ZW = re.compile(r"[​-‏⁠-⁤﻿]")


def clean(s: Any) -> str:
    """Bỏ ký tự zero-width (model qua API trung gian hay chèn vào)."""
    return _ZW.sub("", s or "")


def norm(x: Any) -> str:
    """NFC + casefold + gộp khoảng trắng. Dùng để so chuỗi lỏng."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(x)).casefold()).strip()


def obj(s: Any) -> Any:
    """Đọc JSON từ câu trả lời; bỏ khối ```json``` bao ngoài nếu có. Không phải chuỗi thì trả nguyên."""
    if not isinstance(s, str):
        return s
    s = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", s).strip()
    return json.loads(s)


# ---------------------------------------------------------------- tiền / giờ kiểu Việt (dùng cho val)
_VN_MONEY_SCALE = {
    "nghìn tỷ": Decimal("1e12"), "ngàn tỷ": Decimal("1e12"),
    "tỷ": Decimal("1e9"), "tỉ": Decimal("1e9"),
    "triệu": Decimal("1e6"),
    "nghìn": Decimal("1e3"), "ngàn": Decimal("1e3"),
}


def parse_vn_money(s: str) -> str | None:
    """'1,5 tỷ đồng' -> '1500000000'; không phải tiền kiểu Việt -> None. Đầu vào đã qua norm()."""
    m = re.fullmatch(r"(\d[\d.,]*)\s*(nghìn tỷ|ngàn tỷ|tỷ|tỉ|triệu|nghìn|ngàn)(?:\s*(?:đồng|vnđ|vnd|đ))?", s)
    if m:
        num_s, scale = m.group(1), _VN_MONEY_SCALE[m.group(2)]
    else:
        m = re.fullmatch(r"(\d[\d.,]*)\s*(?:đồng|vnđ|vnd)", s)
        if not m:
            return None
        num_s, scale = m.group(1), Decimal("1")
    if "." in num_s and "," in num_s:
        t = num_s.replace(".", "").replace(",", ".") if num_s.rfind(",") > num_s.rfind(".") else num_s.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", num_s):
        t = num_s.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+", num_s):
        t = num_s.replace(",", "")
    else:
        t = num_s.replace(",", ".")
    try:
        d = Decimal(t) * scale
        return str(d.normalize()) if d.is_finite() else None
    except InvalidOperation:
        return None


def parse_vn_time(s: str) -> str | None:
    """'3h chiều' / '15:00' / '3 giờ 30 chiều' -> 'HH:MM'; không phải giờ -> None."""
    m = re.fullmatch(
        r"(\d{1,2})\s*(?:(h|giờ)\s*(\d{2})?|:\s*(\d{2}))(?:\s*(?:phút|p))?(?:\s*(sáng|trưa|chiều|tối|đêm|am|pm))?", s
    )
    if not m:
        return None
    h = int(m.group(1))
    minute = int(m.group(3) or m.group(4) or 0)
    period = m.group(5)
    if minute >= 60:
        return None
    if period in ("chiều", "tối", "pm"):
        if 1 <= h < 12:
            h += 12
    elif period in ("sáng", "am"):
        if h == 12:
            h = 0
    elif period == "đêm":
        if h == 12:
            h = 0
        elif 7 <= h <= 11:
            h += 12
    elif period == "trưa":
        if 1 <= h <= 4:
            h += 12
    if not (0 <= h <= 23):
        return None
    return f"{h:02d}:{minute:02d}"


def strip_schema_unit(s: Any, desc: str | None) -> Any:
    """Mô tả tham số ghi đơn vị ("(tháng)", "tính bằng năm") thì bỏ đơn vị thừa trong giá trị: '12 tháng' -> '12'."""
    if not desc or not isinstance(s, str):
        return s
    dn = norm(desc)
    sn = norm(s)
    for unit in ("tháng", "năm", "ngày", "tuần", "giờ", "phút"):
        if re.search(
            rf"(?:\(\s*(?:theo\s+|tính theo\s+|tính bằng\s+)?{unit}\s*\)|(?:theo|tính theo|tính bằng|đơn vị[: ]*)\s+{unit}\b)", dn
        ):
            m = re.fullmatch(rf"([+-]?\d+(?:[.,]\d+)?)\s*{unit}", sn)
            if m:
                return m.group(1).replace(",", ".")
    return s


def val(x: Any) -> tuple:
    """Dạng chuẩn để so hai giá trị tham số / JSON: số về Decimal, chuỗi về norm, tiền và giờ Việt về dạng chuẩn."""
    if isinstance(x, bool):
        return ("bool", x)
    if x is None:
        return ("null",)
    if isinstance(x, (int, float, Decimal)):
        return ("num", str(Decimal(str(x)).normalize()))
    if isinstance(x, str):
        s = norm(x)
        if s in ("true", "false"):
            return ("bool", s == "true")
        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?", s):
            return ("num", str(Decimal(s).normalize()))
        mv = parse_vn_money(s)
        if mv is not None:
            return ("num", mv)
        tv = parse_vn_time(s)
        if tv is not None:
            return ("time", tv)
        return ("text", s)
    if isinstance(x, list):
        return ("list", tuple(val(v) for v in x))
    if isinstance(x, dict):
        return ("dict", tuple(sorted((k, val(v)) for k, v in x.items())))
    raise ValueError(f"kiểu không hỗ trợ: {type(x).__name__}")


def alias_variants(base: Any, aliases: dict | None, prefix=lambda parts: parts) -> list:
    """Các bản sao của `base` với mỗi đường dẫn alias nhận một trong các giá trị đã DUYỆT TAY cho đúng câu đó
    (giá trị đầu = vàng). Không có alias -> [base]. Đường dẫn: các khóa / chỉ số nối bằng '.'.
    `prefix` biến đổi danh sách phần của đường dẫn (vd. tool_call chèn 'arguments' sau chỉ số lời gọi)."""
    if not aliases:
        return [base]
    items = sorted(aliases.items())
    out = []
    for combo in itertools.product(*[v for _, v in items]):
        b = copy.deepcopy(base)
        for (path, _), value in zip(items, combo):
            parts = prefix([int(x) if x.isdigit() else x for x in str(path).split(".")])
            node = b
            for part in parts[:-1]:
                node = node[part]
            if isinstance(node, dict) and parts[-1] not in node:
                raise KeyError(f"đường dẫn alias không có trong đáp án: {path}")
            node[parts[-1]] = value
        out.append(b)
    return out


# ---------------------------------------------------------------- làm phẳng bản ghi
def question_text(messages: list[dict] | None) -> str:
    """Ghép nội dung các messages của request thành một đoạn (cùng cách với grade_new.question_text bản cũ)."""
    parts = []
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, list):  # nội dung nhiều phần (text / image): chỉ lấy phần chữ
            c = "\n".join(p.get("text") or "" for p in c if isinstance(p, dict))
        parts.append(c or "")
    return "\n\n".join(parts)


def flatten_record(rec_new: dict) -> tuple[dict, dict]:
    """Bản ghi lồng nhau -> (bản ghi phẳng cho bộ chấm, grading_metadata).

    Ánh xạ: grading=eval.grading, answer=eval.answer, choices=eval.choices, tests=eval.tests, rubric=eval.rubric,
    source=provenance.source, subtype=provenance.irt_subtype, operation=provenance.irt_operation,
    tools=request.tools, question=ghép messages, id=id.
    """
    if not isinstance(rec_new, dict):
        raise GraderError("bản ghi phải là dict")
    ev = rec_new.get("eval") or {}
    prov = rec_new.get("provenance") or {}
    req = rec_new.get("request") or {}
    if "grading" not in ev:
        raise GraderError(f"bản ghi {rec_new.get('id')!r} thiếu eval.grading")
    rec = {
        "id": rec_new.get("id"),
        "grading": ev.get("grading"),
        "answer": ev.get("answer"),
        "choices": ev.get("choices"),
        "tests": ev.get("tests"),
        "rubric": ev.get("rubric"),
        "source": prov.get("source"),
        "subtype": prov.get("irt_subtype"),
        "operation": prov.get("irt_operation"),
        "tools": req.get("tools"),
        "question": question_text(req.get("messages")),
    }
    meta = ev.get("grading_metadata") or {}
    if not isinstance(meta, dict):
        raise GraderError(f"bản ghi {rec_new.get('id')!r}: grading_metadata phải là dict")
    return rec, meta
