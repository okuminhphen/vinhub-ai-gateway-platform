"""Định dạng văn bản request đưa vào encoder và 31 đặc trưng số gốc.

Chỉ dùng các trường của request (question, tools, choices). Không bao giờ đọc nhãn hay đáp án.
Giữ nguyên từng phép tính so với bản đã train để P không đổi.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any


def format_request_text(question: str, tools: list | None = None, choices: list | None = None,
                        prefix: str = "query: ") -> str:
    """Chuỗi đưa vào encoder: prefix + câu hỏi, thêm dòng Tools và Choices nếu có."""
    q = (question or "").strip()
    parts = [f"{prefix}{q}" if prefix else q]
    if tools:
        t_lines = []
        for t in tools:
            fn = t.get("function", t) if isinstance(t, dict) else {}
            if isinstance(fn, dict):
                name = str(fn.get("name") or "").strip()
                desc = " ".join(str(fn.get("description") or "").split())
                if name and desc:
                    t_lines.append(f"{name}: {desc}")
                elif name:
                    t_lines.append(name)
        if t_lines:
            parts.append("Tools: " + " | ".join(t_lines))
    if choices:
        extra = [str(c).strip() for c in choices if str(c).strip() and str(c).strip() not in q]
        if extra:
            parts.append("Choices: " + " | ".join(extra))
    return "\n".join(parts)


_VI_DIACRITICS = set(
    "àáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ"
    "ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐ"
)
_VI_SPECIFIC = set(
    "ăằắẳẵặầấẩẫậềếểễệỉĩịồốổỗộơờớởỡợủũụưừứửữựỳýỷỹỵđảãạẻẽẹỏõọ"
    "ĂẰẮẲẴẶẦẤẨẪẬỀẾỂỄỆỈĨỊỒỐỔỖỘƠỜỚỞỠỢỦŨỤƯỪỨỬỮỰỲÝỶỸỴĐẢÃẠẺẼẸỎÕỌ"
)

_RE_PARAGRAPH = re.compile(r"\n\s*\n+")
_RE_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_RE_BULLET = re.compile(r"(?m)^\s*(?:[-*•–—]|\d+[.)])\s+")
_RE_CODE_HINT = re.compile(
    r"(?:\bdef\s+\w+\s*\(|\bclass\s+\w+\s*[:({]|\bimport\s+[\w.]+|#include\s*<|\bfunction\s+\w*\s*\("
    r"|\bpublic\s+(?:static\s+)?(?:void|int|string|class|boolean)\b|\bconst\s+\w+\s*=|\bSELECT\s+.+?\s+FROM\b"
    r"|=>\s*\{|\bfor\s*\(\s*(?:int|let|var|const)\b)",
    re.IGNORECASE,
)
_RE_LATEX_DELIM = re.compile(r"\$\$[\s\S]+?\$\$|\$[^$\n]{1,300}?\$|\\\([^)]+?\\\)|\\\[[\s\S]+?\\\]")
_RE_LATEX_CMD = re.compile(
    r"\\(?:frac|dfrac|tfrac|sqrt|sum|int|prod|lim|infty|alpha|beta|gamma|delta|theta|lambda|pi|sigma|omega|"
    r"cdot|times|div|pm|leq|geq|neq|approx|equiv|subset|subseteq|in|notin|forall|exists|"
    r"begin|end|left|right|text|mathrm|mathbf|mathbb|vec|hat|bar|overline|underline|binom|log|ln|sin|cos|tan)\b"
)
_PUNCT_SET = set(r"""!"#$%&'()*+,-./:;<=>?@[\]^_`{|}~""")


def detect_vi(text: str) -> tuple[int, float]:
    """Nhận diện tiếng Việt theo tỉ lệ chữ có dấu. Trả về (is_vi, tỉ lệ dấu)."""
    if not text:
        return 0, 0.0
    n_alpha = n_vi = n_vi_spec = 0
    for ch in text:
        if ch.isalpha():
            n_alpha += 1
            if ch in _VI_DIACRITICS:
                n_vi += 1
                if ch in _VI_SPECIFIC:
                    n_vi_spec += 1
    ratio = n_vi / max(n_alpha, 1)
    is_vi = 1 if (ratio >= 0.015 or (n_vi_spec >= 3 and ratio >= 0.005)) else 0
    return is_vi, ratio


def _tool_stats(tools: list | None) -> tuple[int, int, int, int, int]:
    if not tools:
        return 0, 0, 0, 0, 0
    n_tools = len(tools)
    tools_json_chars = len(json.dumps(tools, ensure_ascii=False))
    total_params = max_params = total_req = 0
    for t in tools:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        if not isinstance(fn, dict):
            continue
        params = fn.get("parameters")
        if isinstance(params, dict):
            props = params.get("properties")
            n_p = len(props) if isinstance(props, dict) else 0
            req = params.get("required")
            n_r = len(req) if isinstance(req, list) else 0
        else:
            n_p = n_r = 0
        total_params += n_p
        max_params = max(max_params, n_p)
        total_req += n_r
    return n_tools, tools_json_chars, total_params, max_params, total_req


def extract_features_single(question: str, tools: list | None, choices: list | None, language: str | None,
                            n_tokens_full: int, n_tokens_q: int) -> dict[str, Any]:
    """31 đặc trưng gốc (và vài trường phụ) cho một request, với số token đã đếm sẵn."""
    q = question or ""
    n_chars = len(q)
    req_n_chars = len(format_request_text(q, tools, choices, prefix="query: "))
    n_tools, tools_json_chars, n_p_total, n_p_max, n_req_total = _tool_stats(tools)
    has_choices = 1 if (choices and len(choices) > 0) else 0
    n_choices = len(choices) if choices else 0
    choices_chars = sum(len(str(c)) for c in choices) if choices else 0
    lang_vi_detect, vi_ratio = detect_vi(q)

    lines = q.splitlines()
    paras = [p.strip() for p in _RE_PARAGRAPH.split(q.strip()) if p.strip()] if q.strip() else []
    n_code_fences = q.count("```")
    has_code = 1 if (n_code_fences > 0 or _RE_CODE_HINT.search(q) is not None) else 0
    n_latex = len(_RE_LATEX_DELIM.findall(q)) + len(_RE_LATEX_CMD.findall(q))

    n_digits = n_alpha = n_upper = n_punct = 0
    for ch in q:
        if ch.isdigit():
            n_digits += 1
        elif ch.isalpha():
            n_alpha += 1
            if ch.isupper():
                n_upper += 1
        elif ch in _PUNCT_SET:
            n_punct += 1
    denom = max(n_chars, 1)

    return {
        "n_chars": n_chars,
        "req_n_chars": req_n_chars,
        "log_n_chars": math.log1p(n_chars),
        "n_tokens": int(n_tokens_full),
        "log_n_tokens": math.log1p(n_tokens_full),
        "q_n_tokens": int(n_tokens_q),
        "log_q_n_tokens": math.log1p(n_tokens_q),
        "frac_over_512": float(max(0, n_tokens_full - 512) / max(n_tokens_full, 1)),
        "over_512": 1 if n_tokens_full > 512 else 0,
        "n_words": len(q.split()) if q else 0,
        "n_tools": n_tools,
        "tools_json_chars": tools_json_chars,
        "n_tool_params_total": n_p_total,
        "n_tool_params_max": n_p_max,
        "n_tool_required_params_total": n_req_total,
        "has_choices": has_choices,
        "n_choices": n_choices,
        "choices_chars": choices_chars,
        "lang_vi": 1 if language == "vi" else 0,
        "lang_vi_detect": lang_vi_detect,
        "vi_diacritic_ratio": float(vi_ratio),
        "n_lines": len(lines) if q else 0,
        "n_paragraphs": len(paras),
        "longest_block_chars": max((len(p) for p in paras), default=0),
        "first_para_chars": len(paras[0]) if paras else 0,
        "n_code_fences": n_code_fences,
        "has_code": has_code,
        "n_latex": n_latex,
        "digit_ratio": float(n_digits / denom),
        "upper_ratio": float(n_upper / max(n_alpha, 1)),
        "punct_ratio": float(n_punct / denom),
        "n_urls": len(_RE_URL.findall(q)),
        "n_json_braces": q.count("{") + q.count("}"),
        "n_question_marks": q.count("?"),
        "n_bullets": len(_RE_BULLET.findall(q)),
    }
