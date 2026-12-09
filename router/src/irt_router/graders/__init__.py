"""Bộ chấm câu trả lời LLM cho bản ghi benchmark (8 loại eval.grading), độc lập với project cũ, không gọi API.

    from irt_router.graders import grade, flatten_record, GRADERS, JudgeRequest
    r = grade(response, rec_new)                 # GradeResult(passed, kind, detail)
    r = grade(response, rec_new, judge_fn=fn)    # fn(system, user) -> str, cho llm_judge / ifeval

Loại chấm: exact_match, mcq, json_schema, ifeval, sql_exec, code_tests, tool_call, llm_judge.
"""
from .base import (
    GRADING_KINDS,
    GradeResult,
    GraderError,
    GraderUnavailable,
    JudgeFn,
    JudgeRequest,
    flatten_record,
    norm,
    obj,
    question_text,
)
from .dispatch import GRADERS, grade, grade_flat
from .llm_judge import JUDGE_PASS, JUDGE_SYSTEM, build_judge_request, judge_user, parse_score, pick_judges

__all__ = [
    "GRADERS", "GRADING_KINDS", "GradeResult", "GraderError", "GraderUnavailable", "JudgeFn", "JudgeRequest",
    "JUDGE_PASS", "JUDGE_SYSTEM", "build_judge_request", "flatten_record", "grade", "grade_flat", "judge_user",
    "norm", "obj", "parse_score", "pick_judges", "question_text",
]
