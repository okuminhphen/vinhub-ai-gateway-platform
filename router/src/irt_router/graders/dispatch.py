"""Điểm vào duy nhất: grade(response, rec_new, judge_fn=None) -> GradeResult.

Quy tắc chung:
  - Câu trả lời rỗng -> passed=False.
  - llm_judge không có judge_fn -> passed=None, detail.needs_judge=True.
  - ifeval: luật định dạng (code) rồi giám khảo; không có judge_fn -> kết quả luật kèm detail.needs_judge=True.
  - sql_exec thiếu DB, code_tests thiếu Docker -> ném GraderUnavailable (không nuốt).
"""
from __future__ import annotations

from .base import GradeResult, GraderError, JudgeFn, flatten_record
from .code_tests import grade_code_tests
from .exact_match import grade_exact_match
from .ifeval import grade_ifeval
from .json_schema import grade_json_schema
from .llm_judge import grade_with_judge
from .mcq import grade_mcq
from .sql_exec import grade_sql_exec
from .tool_call import grade_tool_call


def _no_judge(fn):
    """Bọc bộ chấm thuần code để nhận cùng chữ ký (response, rec, meta, judge_fn)."""

    def wrapped(response, rec, meta, judge_fn=None):
        return fn(response, rec, meta)

    wrapped.__name__ = fn.__name__
    wrapped.__doc__ = fn.__doc__
    return wrapped


# loại chấm -> hàm (response, rec_flat, meta, judge_fn) -> (passed | None, detail)
GRADERS = {
    "exact_match": _no_judge(grade_exact_match),
    "mcq": _no_judge(grade_mcq),
    "json_schema": _no_judge(grade_json_schema),
    "sql_exec": _no_judge(grade_sql_exec),
    "code_tests": _no_judge(grade_code_tests),
    "tool_call": _no_judge(grade_tool_call),
    "ifeval": grade_ifeval,
    "llm_judge": grade_with_judge,
}


def grade_flat(response, rec: dict, meta: dict, judge_fn: JudgeFn | None = None) -> GradeResult:
    """Chấm với bản ghi đã phẳng (dùng khi người gọi đã có rec/meta)."""
    kind = rec.get("grading")
    fn = GRADERS.get(kind)
    if fn is None:
        raise GraderError(f"không hỗ trợ grading={kind!r}")
    if not str(response or "").strip():
        return GradeResult(False, kind, {"why": "câu trả lời rỗng"})
    passed, detail = fn(response, rec, meta, judge_fn)
    return GradeResult(passed, kind, detail or {})


def grade(response, rec_new: dict, judge_fn: JudgeFn | None = None) -> GradeResult:
    """Chấm câu trả lời `response` cho bản ghi benchmark lồng nhau `rec_new`."""
    rec, meta = flatten_record(rec_new)
    return grade_flat(response, rec, meta, judge_fn)
