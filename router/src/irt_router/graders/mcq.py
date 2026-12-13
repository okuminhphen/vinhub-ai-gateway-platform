"""Chấm trắc nghiệm (mcq): đáp án là chữ cái; câu trả lời dài thì lấy chữ cái chốt ở dòng cuối."""
from __future__ import annotations

import re

from .base import norm

_MCQ_KEY = (
    r"(?:đáp án(?: đúng| cuối cùng)?|phương án(?: đúng)?|lựa chọn(?: đúng)?|chọn|"
    r"(?:the )?(?:correct |final |best )?(?:answer|choice|option))"
)


def mcq_final(s: str, rec: dict) -> str | None:
    """Chữ cái chốt ở DÒNG CUỐI của câu trả lời dài; không rõ thì None.
    Nhận: dòng chỉ có chữ cái; "X. <đúng nội dung phương án X>"; câu kết "... đáp án (đúng) là X" / "... answer is X"."""
    lines = [x for x in s.splitlines() if re.search(r"\w", x)]
    if not lines:
        return None

    def strip(x):
        return re.sub(r"\\(?:boxed|text|mathbf)\b|[*_`${}\[\]\\]|^\s*[#>-]+", "", x).strip()

    t = re.sub(r"^[^\w(]+", "", strip(lines[-1]))  # bỏ ✅ → đầu dòng
    opts = {c.split(".", 1)[0].strip(): c.split(".", 1)[1] for c in rec.get("choices") or [] if "." in c}

    def flat(x):
        return re.sub(r"[\W_]+", "", strip(x)).casefold()

    pre = r"(?:(?:vậy|do đó|therefore|thus|so)[ ,:]*)?(?:" + _MCQ_KEY + r"\s*(?:là|is)?\s*[:：]?\s*)?"
    m = re.fullmatch(pre + r"\(?([A-Z])\)?\s*[.。!]?", t, re.I)
    if not m:
        m2 = re.fullmatch(pre + r"\(?([A-Z])\)?\s*[.):\-–]\s*(.+)", t, re.I)
        if m2 and m2.group(1).upper() in opts and flat(m2.group(2)) == flat(opts[m2.group(1).upper()]):
            m = m2
    if not m:
        m = re.search(
            r"(?<!không )(?<!not )\b" + _MCQ_KEY + r"\s*(?:là|is)?\s*[:：]?\s*\(?((?-i:[A-Z]))\)?\s*[.。!]?$", t, re.I
        )
    if not m:
        return None
    x = m.group(1)
    if not x.isupper():
        return None
    return x if not opts or x in opts else None


def grade_mcq(response, rec: dict, meta: dict) -> tuple[bool, dict]:
    """Đạt khi: cả câu trả lời chỉ là chữ cái đáp án; hoặc "B. <đúng nội dung phương án B>"; hoặc mcq_final == answer."""
    s = str(response or "").strip()
    a = str(rec.get("answer"))
    if not s:
        return False, {"pred": None, "gold": a}
    if re.fullmatch(r"\s*\(?" + re.escape(a) + r"\)?[.。]?\s*", s, re.I):
        return True, {"pred": a, "gold": a, "how": "letter"}
    # "B. <đúng nội dung phương án B>" là cùng lựa chọn, không phải lý luận thêm.
    opt = next((c for c in rec.get("choices") or [] if c.split(".", 1)[0].strip() == a), None)
    if opt and norm(re.sub(r"^\(?([A-Z])\)?[.)]", r"\1.", s)) == norm(opt):
        return True, {"pred": a, "gold": a, "how": "option_text"}
    pred = mcq_final(s, rec)
    return pred == a, {"pred": pred, "gold": a, "how": "final_line"}
