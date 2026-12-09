"""Chấm exact_match: số (sai số làm tròn), chuỗi chuẩn hóa, alias, tiền / ngày / giờ kiểu Việt, số tài chính (vifinbench).

Gộp từ bản cũ: scripts/label/graders.py (final_answer, norm_ans, to_number, grade_exact),
scripts/label/graders_new.py (vn_num, grade_vn_exact) và scripts/irt/graders.py (_exact_match_extra, nhánh exact_match của grade).
Thứ tự thử giữ nguyên bản cũ:
  1. khớp alias (meta.answer_aliases, mặc định [answer]) sau norm / _norm_alias;
  2. vifinbench -> grade_vn_exact, nguồn khác -> grade_exact;
  3. _exact_match_extra (ngày Anh/Việt, khoảng, phân số giây, kích thước, tiền Ấn, km xấp xỉ, simpleqa);
  4. (không phải vifinbench) so Decimal với sai số 1e-6 tương đối.
"""
from __future__ import annotations

import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation
from fractions import Fraction

from .base import clean, norm

# ---------------------------------------------------------------- bản cũ scripts/label/graders.py


def final_answer(resp: str) -> str:
    """Câu trả lời cuối: sau 'Đáp án cuối:', hoặc \\boxed{} cuối, hoặc dòng cuối không rỗng."""
    m = re.findall(r"đáp án cuối\s*(?:là|:)\s*(.+)", resp, re.I)
    if m:
        return m[-1].strip()
    boxed = re.findall(r"\\boxed\{(.+?)\}\s*\$?", resp)
    if boxed:
        return boxed[-1]
    lines = [line for line in resp.strip().split("\n") if line.strip()]
    return lines[-1] if lines else ""


def norm_ans(s) -> str:
    """Chuẩn hóa chuỗi đáp án: bỏ \\boxed, \\text, $, dấu chấm cuối, gộp khoảng trắng, chữ thường."""
    s = str(s).strip()
    s = re.sub(r"\\boxed\{(.*)\}", r"\1", s)
    s = s.replace("\\dfrac", "\\frac").replace("\\tfrac", "\\frac").replace("\\left", "").replace("\\right", "")
    s = re.sub(r"\\text\{([^}]*)\}", r"\1", s)
    s = s.replace("$", "").replace("\\!", "").replace("\\,", "").replace("**", "")
    s = s.strip().rstrip(".").strip()
    return re.sub(r"\s+", " ", s).lower()


def to_number(s) -> float | None:
    """Đọc số từ chuỗi đáp án (kiểu Việt 1.577,00; phần trăm; \\frac; phân số a/b); không đọc được -> None."""
    s = norm_ans(s).replace(" ", "")
    s = re.sub(r"(usd|đô(la)?|đồng|vnđ|triệu|million|millions)", "", s)
    s = s.replace("\\$", "").replace("$", "").strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+(,\d+)?", s):  # kiểu Việt: 1.577,00
        s = s.replace(".", "").replace(",", ".")
    m = re.fullmatch(r"\\frac\{(-?[\d.]+)\}\{(-?[\d.]+)\}", s)
    if m:
        try:
            return float(Fraction(m.group(1)) / Fraction(m.group(2)))
        except (ValueError, ZeroDivisionError):
            return None
    s = s.replace("%", "")
    if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", s):
        s = s.replace(",", "")
    s = s.replace(",", ".") if re.fullmatch(r"-?\d+,\d+", s) else s
    try:
        if re.fullmatch(r"-?\d+/\d+", s):
            return float(Fraction(s))
        return float(s)
    except Exception:
        return None


def grade_exact(resp: str, gold, question: str | None = None) -> tuple[bool, dict]:
    """Số: sai số theo số chữ số thập phân của đáp án nguồn, nhận cả dạng % (×100 / ÷100) khi có dấu %.
    Chuỗi: so sau norm_ans. (Bản cũ có equiv_fn hỏi LLM; ở đây bỏ.)"""
    resp = re.sub(r"(\d)[ \t]*\n[ \t]*(\d)", r"\1\2", clean(resp))  # nối số bị ngắt dòng giữa chừng ("7\n2" -> "72")
    pred = final_answer(resp)
    a, b = to_number(pred), to_number(gold)
    if a is not None and b is not None:
        m = re.search(r"\.(\d+)", str(gold).replace(",", ""))
        tol = 0.5 * 10 ** -len(m.group(1)) if m else 0.0
        # Đổi đơn vị chỉ khi có dấu % tường minh; số trần không được đạt chỉ vì gấp 100 lần.
        candidates = [a]
        if "%" in str(gold) and "%" not in pred:
            candidates.append(a * 100)
        elif "%" in pred and "%" not in str(gold):
            candidates.append(a / 100)
        ok = any(abs(c - b) <= tol + 1e-9 or math.isclose(c, b, rel_tol=1e-4) for c in candidates)
        return ok, {"pred": pred, "gold": gold, "how": "number"}
    np_, ng = norm_ans(pred), norm_ans(gold)
    return np_ == ng, {"pred": pred, "gold": gold, "how": "string"}


# ---------------------------------------------------------------- bản cũ scripts/label/graders_new.py (số tài chính VN)


def vn_num(s) -> float | None:
    """Đọc số kiểu báo cáo tài chính Việt: '(17.185.737.274) VND' -> -17185737274; '1.234,5 tỷ' -> 1.2345e12."""
    s = unicodedata.normalize("NFC", str(s)).replace("−", "-").replace("–", "-").replace("\u00a0", " ").replace("**", "")
    m = re.search(r"(\()?\s*(-)?\s*(\d[\d.,]*\d|\d)\s*(\))?\s*(nghìn tỷ|ngàn tỷ|tỷ|tỉ|triệu|nghìn)?", s)
    if not m:
        return None
    t = m[3]
    if "." in t and "," in t:
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif re.fullmatch(r"\d{1,3}(\.\d{3}){2,}|[1-9]\d{0,2}(\.\d{3})", t):
        t = t.replace(".", "")
    elif re.fullmatch(r"\d{1,3}(,\d{3}){2,}", t):
        t = t.replace(",", "")
    else:
        t = t.replace(",", ".")
    try:
        v = float(t)
    except ValueError:
        return None
    if m[2] or (m[1] and m[4]):
        v = -v
    mul = {"nghìn tỷ": 1e12, "ngàn tỷ": 1e12, "tỷ": 1e9, "tỉ": 1e9, "triệu": 1e6, "nghìn": 1e3, None: 1}[m[5]]
    return v * mul


def grade_vn_exact(resp: str, gold, question: str | None = None) -> tuple[bool, dict]:
    """Đáp án dạng số tài chính Việt: sai số 0,6 ở chữ số thập phân cuối (hoặc 0,5 nếu số nguyên); còn lại -> grade_exact."""
    pred = final_answer(clean(resp))
    b = vn_num(gold)
    numeric = bool(
        re.fullmatch(
            r"\(?-?[\d.,]+\)?\s*(VND|%|lần|cổ phiếu|đồng|đồng/cổ phiếu|VND/cổ phiếu|điểm phần trăm|ngày|vòng|người|USD)?",
            str(gold).strip(),
        )
    )
    if numeric and b is not None:
        a = vn_num(pred)
        if a is None:
            return False, {"pred": pred, "gold": gold, "how": "vn_number"}
        m = re.search(r",(\d{1,4})(?!\d)", str(gold))
        tol = 0.6 * 10 ** -len(m[1]) if m else 0.5
        return abs(a - b) <= tol, {"pred": pred, "gold": gold, "how": "vn_number"}
    return grade_exact(resp, gold, question)


# ---------------------------------------------------------------- bản cũ scripts/irt/graders.py (_exact_match_extra)
_EN_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
_EN_MON_RE = "|".join(sorted(_EN_MONTHS, key=len, reverse=True))


def norm_alias(x) -> str:
    """norm() + thống nhất dấu nháy + bỏ dấu chấm cuối."""
    s = norm(x).replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    return s.rstrip(".。").strip()


def _parse_en_date(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s+({_EN_MON_RE})\.?,?\s+(\d{{4}})", s)
    if m:
        d, mo, y = int(m.group(1)), _EN_MONTHS[m.group(2)], int(m.group(3))
        if 1 <= d <= 31:
            return (y, mo, d)
    m = re.fullmatch(rf"({_EN_MON_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})", s)
    if m:
        mo, d, y = _EN_MONTHS[m.group(1)], int(m.group(2)), int(m.group(3))
        if 1 <= d <= 31:
            return (y, mo, d)
    m = re.fullmatch(rf"({_EN_MON_RE})\.?,?\s+(\d{{4}})", s)
    if m:
        return (int(m.group(2)), _EN_MONTHS[m.group(1)])
    return None


def _parse_vn_date(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(r"(?:ngày\s+)?(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", s)
    if not m:
        return None
    d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return (y, mo, d) if 1 <= d <= 31 and 1 <= mo <= 12 else None


def _parse_vn_range(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(r"(?:từ\s+)?0*(\d+(?:[.,]\d+)?)\s*(?:đến|tới|-|–|—)\s*0*(\d+(?:[.,]\d+)?)(?:\s+(.+))?", s)
    if not m:
        return None
    try:
        a = Decimal(m.group(1).replace(",", ".")).normalize()
        b = Decimal(m.group(2).replace(",", ".")).normalize()
    except InvalidOperation:
        return None
    unit = norm(m.group(3) or "").rstrip(".").strip()
    return (a, b, unit)


def _strip_num_prefix(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(r"(năm|season|day|no\.?)\s+(\d+)", s)
    if m:
        return (m.group(1).rstrip("."), m.group(2))
    if re.fullmatch(r"\d+", s):
        return ("", s)
    return None


def _norm_simpleqa(x) -> str:
    s = unicodedata.normalize("NFKD", str(x))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = s.replace('"', "").replace(",", " ")
    return re.sub(r"\s+", " ", s.casefold()).strip().rstrip(".").strip()


def _parse_inr(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(r"(rs\.?|₹|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|lakhs?)?(?:\s*(rupees?|rs\.?|inr))?", s)
    if not m:
        return None
    marker = bool(m.group(1) or m.group(3) or m.group(4))
    num_s = m.group(2).replace(",", "")
    unit = (m.group(3) or "").rstrip("s")
    mul = Decimal("1e7") if unit == "crore" else (Decimal("1e5") if unit == "lakh" else Decimal("1"))
    try:
        d = (Decimal(num_s) * mul).normalize()
        return (d, marker) if d.is_finite() else None
    except InvalidOperation:
        return None


def _parse_frac_time(x):
    s = norm(x).rstrip(".").strip()
    m = re.fullmatch(r"(\d[\d,]*)\s*/\s*(\d[\d,]*)(?:\s*(s|sec|secs|second|seconds))?", s)
    if not m:
        return None
    try:
        f = Fraction(int(m.group(1).replace(",", "")), int(m.group(2).replace(",", "")))
    except (ValueError, ZeroDivisionError):
        return None
    return (f, "s" if m.group(3) else "")


def _parse_dim(x):
    s = norm(x).rstrip(".").strip()
    u_re = r"(cm|mm|m|in|inch|inches|ft)"
    m = re.fullmatch(rf"(\d+(?:\.\d+)?)\s*{u_re}?\s*[x×]\s*(\d+(?:\.\d+)?)\s*{u_re}?", s)
    if not m:
        return None
    u1, u2 = m.group(2) or "", m.group(4) or ""

    def canon(u):
        return "in" if u in ("in", "inch", "inches") else u

    u1, u2 = canon(u1), canon(u2)
    if u1 and u2 and u1 != u2:
        return None
    try:
        return (Decimal(m.group(1)).normalize(), Decimal(m.group(3)).normalize(), u2 or u1)
    except InvalidOperation:
        return None


def _parse_approx_km(x):
    s = norm(x).rstrip(".").strip()
    s = re.sub(r"^(?:approximately|about|approx\.?|roughly|~)\s*", "", s)
    m = re.fullmatch(r"(\d+(?:\.\d+)?)(?:\s*(km|kilometers?|kilometres?))?", s)
    if not m:
        return None
    try:
        return (Decimal(m.group(1)).normalize(), bool(m.group(2)))
    except InvalidOperation:
        return None


def exact_match_extra(s: str, gold, rec: dict) -> bool:
    """Các dạng tương đương bổ sung: ngày (Anh/Việt), khoảng số, phân số giây, kích thước, tiền Ấn, km xấp xỉ, simpleqa bỏ dấu."""
    g = str(gold or "").strip()
    if not g:
        return False
    for fn in (_parse_en_date, _parse_vn_date, _parse_vn_range, _parse_frac_time, _parse_dim):
        a, b = fn(s), fn(g)
        if a is not None and b is not None and a == b:
            return True
    pa, pb = _strip_num_prefix(s), _strip_num_prefix(g)
    if pa is not None and pb is not None and pa[1] == pb[1] and (pa[0] == pb[0] or not pa[0] or not pb[0]):
        return True
    ia, ib = _parse_inr(s), _parse_inr(g)
    if ia is not None and ib is not None and (ia[1] or ib[1]) and ia[0] == ib[0]:
        return True
    ka, kb = _parse_approx_km(s), _parse_approx_km(g)
    if ka is not None and kb is not None and ka[0] == kb[0]:
        if ka[1] and kb[1]:
            return True
        if (ka[1] or kb[1]) and re.search(r"\b(?:kilometers?|kilometres?|km)\b", norm(rec.get("question") or "")):
            return True
    if rec.get("source") == "simpleqa":
        ns, ng = _norm_simpleqa(s), _norm_simpleqa(g)
        if ns and ns == ng:
            return True
    return False


# ---------------------------------------------------------------- điểm vào


def grade_exact_match(response, rec: dict, meta: dict) -> tuple[bool, dict]:
    """Chấm exact_match theo đúng thứ tự của bản cũ. Trả (đạt, chi tiết)."""
    s = str(response or "").strip()
    gold = rec.get("answer")
    if not s:
        return False, {"how": "empty"}
    aliases = meta.get("answer_aliases") or [gold]
    for a in aliases:
        if norm(s) == norm(a) or norm_alias(s) == norm_alias(a):
            return True, {"how": "alias", "matched": a}
    is_fin = rec.get("source") == "vifinbench"
    ok, info = grade_vn_exact(s, gold, rec.get("question")) if is_fin else grade_exact(s, gold, rec.get("question"))
    if ok:
        return True, info
    if exact_match_extra(s, gold, rec):
        return True, {"how": "extra", "pred": s}
    if is_fin:
        return False, info
    try:
        a, b = Decimal(s.replace(",", ".")), Decimal(str(gold).replace(",", "."))
        ok = a.is_finite() and b.is_finite() and abs(a - b) <= max(Decimal("1e-8"), abs(b) * Decimal("1e-6"))
        return ok, {"how": "decimal", "pred": s, "gold": gold}
    except (InvalidOperation, ValueError):
        return False, info
