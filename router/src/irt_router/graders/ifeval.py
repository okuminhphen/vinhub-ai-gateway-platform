"""Chấm ifeval: luật định dạng (code, theo nghĩa của Google IFEval) VÀ giám khảo nội dung >= 7.

- `ifeval_rule(i, k, t, prompt)`: một luật; gộp 12 luật của scripts/label/graders_new._rule và 7 luật mở rộng
  của scripts/irt/graders.ifeval_rule.
- `ifeval_passed(meta, s, prompt)`: mọi luật trong meta.instructions / meta.kwargs đều đạt
  (riêng punctuation:no_comma được kiểm trên phần thân sau khi bỏ đoạn lặp đề của combination:repeat_prompt).
- `grade_ifeval(...)`: luật trượt -> False; luật đạt mà không có judge_fn -> passed=True kèm needs_judge=True;
  có judge_fn -> điểm giám khảo >= pass_score.
"""
from __future__ import annotations

import json
import re
import unicodedata

from .base import JudgeFn, norm
from .llm_judge import JUDGE_PASS, judge_once

IFEVAL_EXTRA = {
    "combination:repeat_prompt", "startend:end_checker", "combination:two_responses",
    "length_constraints:number_paragraphs", "length_constraints:nth_paragraph_first_word",
    "detectable_format:constrained_response", "detectable_format:json_format",
}
CONSTRAINED = (
    "My answer is yes.", "My answer is no.", "My answer is maybe.",
    "Câu trả lời của tôi là có.", "Câu trả lời của tôi là không.", "Câu trả lời của tôi là có thể.",
)
_EDGE = " \t\n\"'“”‘’«»*_`"


def _legacy_rule(i: str, k: dict, t: str) -> bool:
    """12 luật của bản cũ (scripts/label/graders_new._rule)."""
    s = t.strip()
    w = re.findall(r"\w+(?:[-'’]\w+)*", s)
    low = s.lower()

    def cmp(n, m):
        return n >= m if k.get("relation", "at least") == "at least" else n < m

    if i == "keywords:existence":
        return all(x.lower() in low for x in k["keywords"])
    if i == "keywords:forbidden_words":
        return not any(re.search(rf"(?<!\w){re.escape(x.lower())}(?!\w)", low) for x in k["forbidden_words"])
    if i == "length_constraints:number_words":
        return cmp(len(w), k["num_words"])
    if i == "length_constraints:number_sentences":
        return cmp(len([x for x in re.split(r"(?<=[.!?…])\s+|\n+", s) if re.search(r"\w", x)]), k["num_sentences"])
    if i == "startend:quotation":
        return len(s) > 1 and s[0] in "\"“" and s[-1] in "\"”"
    if i == "detectable_format:multiple_sections":
        return len(re.findall(rf"{re.escape(k['section_spliter'])}\s*\d+", s)) >= k["num_sections"]
    if i == "detectable_content:number_placeholders":
        return len(re.findall(r"\[[^\[\]]+\]", s)) >= k["num_placeholders"]
    if i == "punctuation:no_comma":
        return "," not in s
    if i == "detectable_format:number_bullet_lists":
        return len(re.findall(r"^\s*[*-]\s+\S", s, re.M)) == k["num_bullets"]
    if i == "detectable_format:number_highlighted_sections":
        return len(re.findall(r"\*+[^\n*]+\*+", s)) >= k["num_highlights"]
    if i == "detectable_format:title":
        return bool(re.search(r"<<[^\n]+>>", s))
    if i == "detectable_content:postscript":
        m = k["postscript_marker"].replace(".", "")
        return bool(re.search(r"\b" + r"\.?\s*".join(m) + r"\b\.?", s))
    raise ValueError(f"luật IFEval không hỗ trợ: {i}")


def ifeval_rule(i: str, k: dict, t: str, prompt: str = "") -> bool:
    """Kiểm một luật IFEval `i` với tham số `k` trên văn bản `t`; `prompt` là đề (cho constrained_response)."""
    s = t.strip()
    if i == "combination:repeat_prompt":
        return norm(s).startswith(norm(k["prompt_to_repeat"]))
    if i == "startend:end_checker":
        end_edge = _EDGE + "."
        return norm(s.rstrip(end_edge)).endswith(norm(str(k["end_phrase"]).strip().rstrip(end_edge)))
    if i == "combination:two_responses":
        parts = s.split("******")
        return len(parts) == 2 and all(p.strip() for p in parts) and norm(parts[0]) != norm(parts[1])
    if i == "length_constraints:number_paragraphs":
        ps = re.split(r"\s?\*\*\*\s?", s)
        n = len(ps)
        for j, p in enumerate(ps):
            if not p.strip():
                if j in (0, len(ps) - 1):
                    n -= 1
                else:
                    return False
        return n == k["num_paragraphs"]
    if i == "length_constraints:nth_paragraph_first_word":
        ps = [p for p in re.split(r"\n\s*\n", s) if p.strip()]
        if len(ps) != k["num_paragraphs"] or len(ps) < k["nth_paragraph"]:
            return False
        head = norm(ps[k["nth_paragraph"] - 1].lstrip(_EDGE))
        w = norm(k["first_word"])
        return head.startswith(w) and (len(head) == len(w) or not head[len(w)].isalnum())
    if i == "detectable_format:constrained_response":
        opts = set(CONSTRAINED) | set(re.findall(r"['\"“]([^'\"”\n]{6,80}[.!?])['\"”]", prompt))
        return any(o in s for o in opts)
    if i == "detectable_format:json_format":
        x = re.sub(r"^\s*```(?:json|Json|JSON)?\s*|\s*```\s*$", "", s)
        try:
            json.loads(x)
            return True
        except ValueError:
            return False
    return _legacy_rule(i, k, t)


def _strip_repeated_prompt(s: str, ptr: str) -> str:
    """Bỏ đoạn lặp đề ở đầu câu trả lời (so theo từ, không phân biệt hoa thường)."""
    s_nfc = unicodedata.normalize("NFC", s)
    tokens = unicodedata.normalize("NFC", str(ptr or "")).strip().split()
    if not tokens:
        return s_nfc
    pat = r"^\s*" + r"\s+".join(re.escape(tok) for tok in tokens)
    m = re.match(pat, s_nfc, re.I)
    return s_nfc[m.end():] if m else s_nfc


def ifeval_passed(meta: dict, s: str, prompt: str = "") -> bool:
    """Mọi luật đều đạt? punctuation:no_comma được kiểm trên thân (bỏ đoạn lặp đề nếu có repeat_prompt)."""
    pairs = list(zip(meta["instructions"], meta["kwargs"]))
    body_no_comma = s
    for i, k in pairs:
        if i == "combination:repeat_prompt" and k and k.get("prompt_to_repeat"):
            if ifeval_rule(i, k, s, prompt):
                body_no_comma = _strip_repeated_prompt(s, k["prompt_to_repeat"])
            break
    return all(ifeval_rule(i, k or {}, body_no_comma if i == "punctuation:no_comma" else s, prompt) for i, k in pairs)


def failed_rules(meta: dict, s: str, prompt: str = "") -> list[str]:
    """Danh sách luật trượt (để soát lỗi)."""
    out = []
    for i, k in zip(meta["instructions"], meta["kwargs"]):
        try:
            if not ifeval_rule(i, k or {}, s, prompt):
                out.append(i)
        except (ValueError, KeyError, TypeError):
            out.append(i)
    return out


def grade_ifeval(response, rec: dict, meta: dict, judge_fn: JudgeFn | None = None,
                 pass_score: float = JUDGE_PASS) -> tuple[bool | None, dict]:
    """Luật định dạng rồi giám khảo nội dung. Không có judge_fn: trả kết quả luật, detail.needs_judge=True."""
    s = str(response or "").strip()
    if not s:
        return False, {"rules_ok": False, "needs_judge": False, "why": "câu trả lời rỗng"}
    prompt = rec.get("question") or ""
    try:
        rules_ok = ifeval_passed(meta, s, prompt)
    except (ValueError, KeyError, TypeError) as e:
        return False, {"rules_ok": False, "needs_judge": False, "why": f"lỗi luật: {e}"}
    if not rules_ok:
        return False, {"rules_ok": False, "needs_judge": False, "failed_rules": failed_rules(meta, s, prompt)}
    if judge_fn is None:
        return True, {"rules_ok": True, "needs_judge": True}
    score, info = judge_once(response, rec, judge_fn)
    info.update(rules_ok=True, needs_judge=False)
    if score is None:
        return None, info
    return score >= pass_score, info
