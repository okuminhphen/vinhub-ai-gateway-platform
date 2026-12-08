"""Gộp 4 phần điểm ô (data/gateway/v1/cell_scores/part_*.jsonl) thành data/gateway/v1/cell_scores.jsonl.

Quy tắc chốt 2026-12-08 (người dùng):
- Chỉ với code_tests/json_schema/tool_call (điểm tính lại bằng máy): ô pass=True (kể cả do LLM chấm lại đã duyệt) mà điểm tính lại < 10 → 10 (tôn trọng quyết định chấm lại).
- Ô pass=False mà điểm tính lại = 10 → 0 (giữ trượt như cũ).
- Ô không có điểm (model không trả lời) → 0.
Bậc (sửa 2026-12-08, bản 3 bậc; bản 4 bậc cũ lưu ở cell_scores_4bac.jsonl):
- llm_judge, ifeval (giám khảo chấm): 0–4 → 0, 5–6 → 1, 7–10 → 2. Bỏ mốc 9 vì mức ≥9 phụ thuộc giám khảo.
- code_tests, json_schema, tool_call (điểm tỉ lệ): < 5 → 0, 5 đến < 10 → 1, đúng 10 → 2 (chỉ 100% mới lên bậc cao nhất).
- mcq, exact_match, sql_exec (đúng/sai): 0 → 0, 10 → 2.
Bậc 2 = "đạt", khớp pass cũ.
Chạy: .venv/Scripts/python.exe scripts/router/v2/merge_cell_scores.py
"""
from __future__ import annotations

import collections
import glob
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
V1 = ROOT / "data/gateway/v1"
OUT = V1 / "cell_scores.jsonl"
REPORT = ROOT / "reports/router/irt_diem/gop_diem_o.md"


RECOMPUTED = {"code_tests", "json_schema", "tool_call"}  # chỉ loại điểm tính lại bằng máy mới đối chiếu pass


JUDGED = {"llm_judge", "ifeval"}


def bucket(s: float, grading: str) -> int:
    if grading in RECOMPUTED:
        return 2 if s >= 10 else 1 if s >= 5 else 0
    if grading in JUDGED:
        return 2 if s >= 7 else 1 if s >= 5 else 0
    return 2 if s >= 10 else 0  # đúng/sai


def main() -> None:
    passmap = {}
    for line in open(V1 / "matrix.jsonl", encoding="utf-8"):
        c = json.loads(line)
        if c.get("run", 1) == 1:
            passmap[(c["item_id"], c["model"])] = c.get("pass")
    rows = []
    for f in sorted(glob.glob(str(V1 / "cell_scores/part_*.jsonl"))):
        rows += [json.loads(l) for l in open(f, encoding="utf-8")]
    fix = collections.Counter()
    for r in rows:
        p = passmap.get((r["item_id"], r["model"]))
        s = r["score_0_10"]
        r["score_raw"] = s
        r["adjust"] = None
        if s is None:
            s, r["adjust"] = 0.0, "null_to_0"
        elif r["grading"] in RECOMPUTED and p is True and s < 10:
            s, r["adjust"] = 10.0, "pass_true_to_10"
        elif r["grading"] in RECOMPUTED and p is False and s >= 10:
            s, r["adjust"] = 0.0, "pass_false_to_0"
        r["score_0_10"] = float(s)
        r["bucket"] = bucket(s, r["grading"])
        if r["adjust"]:
            fix[(r["grading"], r["adjust"])] += 1
    keys = collections.Counter((r["item_id"], r["model"]) for r in rows)
    assert all(v == 1 for v in keys.values()), "trùng (câu, model)"
    with OUT.open("w", encoding="utf-8") as fp:
        for r in rows:
            fp.write(json.dumps(r, ensure_ascii=False) + "\n")

    lines = ["# Gộp điểm ô (2026-12-08)", "", f"- Tổng ô: {len(rows)}; file: `data/gateway/v1/cell_scores.jsonl`", "",
             "## Ô đã chỉnh", "", "| grading | chỉnh | số ô |", "|---|---|---:|"]
    lines += [f"| {g} | {a} | {n} |" for (g, a), n in sorted(fix.items())]
    lines += ["", "## Phân bố bậc theo grading", "", "| grading | bậc 0 | bậc 1 | bậc 2 |", "|---|---:|---:|---:|"]
    bg = collections.defaultdict(collections.Counter)
    for r in rows:
        bg[r["grading"]][r["bucket"]] += 1
    lines += [f"| {g} | " + " | ".join(str(bg[g][k]) for k in range(3)) + " |" for g in sorted(bg)]
    lines += ["", "## Phân bố bậc theo model", "", "| model | bậc 0 | bậc 1 | bậc 2 |", "|---|---:|---:|---:|"]
    bm = collections.defaultdict(collections.Counter)
    for r in rows:
        bm[r["model"]][r["bucket"]] += 1
    lines += [f"| {m} | " + " | ".join(str(bm[m][k]) for k in range(3)) + " |" for m in sorted(bm)]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
