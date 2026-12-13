"""Chấm json_schema: JSON trả về phải hợp lệ theo schema (Draft 2020-12, không cho $ref ngoài) VÀ bằng đáp án
(so same_json, cho phép các giá trị tương đương đã duyệt tay trong meta.json_aliases)."""
from __future__ import annotations

import json
import math
from functools import lru_cache

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError

from .base import alias_variants, obj


@lru_cache(maxsize=128)
def schema_validator(serialized: str) -> Draft202012Validator:
    """Validator cho schema (đã json.dumps sort_keys để cache). Chặn $ref / $dynamicRef trỏ ra ngoài tài liệu."""
    schema = json.loads(serialized)

    def no_remote_refs(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in ("$ref", "$dynamicRef") and isinstance(x, str) and not x.startswith("#"):
                    raise SchemaError("không cho phép tham chiếu ngoài ($ref không bắt đầu bằng '#')")
                no_remote_refs(x)
        elif isinstance(v, list):
            for x in v:
                no_remote_refs(x)

    no_remote_refs(schema)
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_schema(x, s) -> bool:
    """x hợp lệ theo schema s? Schema hỏng hoặc không hợp lệ -> False."""
    try:
        schema_validator(json.dumps(s, sort_keys=True, ensure_ascii=False)).validate(x)
        return True
    except (ValidationError, SchemaError, ValueError, TypeError):
        return False


def same_json(a, b) -> bool:
    """So hai giá trị JSON chặt: bool khác số; số bằng nhau (hữu hạn); dict cùng khóa; list cùng thứ tự."""
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isfinite(a) and math.isfinite(b) and a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return set(a) == set(b) and all(same_json(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same_json(x, y) for x, y in zip(a, b))
    return a == b


def grade_json_schema(response, rec: dict, meta: dict) -> tuple[bool, dict]:
    """Đạt khi JSON đọc được, hợp lệ theo meta.json_schema và bằng một biến thể alias của đáp án."""
    try:
        pred = obj(response)
        gold = obj(rec.get("answer"))
        schema = meta["json_schema"]
    except (ValueError, TypeError, KeyError):
        return False, {"why": "không đọc được JSON hoặc thiếu json_schema"}
    if not validate_schema(pred, schema):
        return False, {"why": "không hợp lệ theo schema"}
    try:
        # json_aliases: {"<khóa>[.<chỉ số>.<khóa>...]": [vàng, tương đương...]} duyệt tay cho riêng câu này
        variants = alias_variants(gold, meta.get("json_aliases"))
    except (KeyError, IndexError, TypeError):
        return False, {"why": "json_aliases không khớp đáp án"}
    ok = any(same_json(pred, g) for g in variants)
    return ok, {"why": None if ok else "khác đáp án"}
