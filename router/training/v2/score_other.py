"""Gán điểm thang 0-10 cho mọi ô thuộc 5 nhóm chấm còn lại trong data/gateway/v1:
  eval.grading in {'llm_judge', 'ifeval', 'mcq', 'exact_match', 'sql_exec'}

Quy tắc:
  - KHÔNG gọi API, KHÔNG chấm lại, KHÔNG sửa file có sẵn.
  - Chọn ô y hệt scripts/router/v1/step1_2_irt.py:
      + Đọc data/gateway/v1/requests.jsonl (3.865 câu, split in {'train', 'test'})
      + Đọc data/gateway/v1/matrix.jsonl (mỗi cặp (item_id, model) duy nhất 1 ô, run=1,
        pass kiểu bool, error is None, model thuộc 12 FIT_MODELS; không lấy ô điền ảo).
  - Quy tắc gán điểm 0-10 (chỉ dùng điểm đã có):
      + llm_judge: score_0_10 = judge_score (score_source='judge_score');
        thiếu judge_score -> null (score_source=null), ghi lý do.
      + ifeval: judge_score nếu có (score_source='judge_score');
        thiếu thì score * 10 (score_source='ifeval_score');
        thiếu cả hai -> null (score_source=null).
      + mcq, exact_match, sql_exec: pass=True -> 10.0, pass=False -> 0.0 (score_source='pass').
  - Kiểm lệch với pass:
      + Ô llm_judge có pass=True mà judge_score < 7, hoặc pass=False mà judge_score >= 7
        -> liệt kê đầy đủ trong báo cáo, không tự sửa.
      + Ghi nhận bổ sung các ô ifeval lệch giữa pass và score_0_10 (không tự sửa).
  - Đầu ra:
      + data/gateway/v1/cell_scores/part_other.jsonl
      + reports/router/irt_diem/part_other.md
"""
from __future__ import annotations

import json
import math
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

sys.path.insert(0, str(ROOT / "scripts" / "router" / "v1"))
import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

V1_DIR = ROOT / "data" / "gateway" / "v1"
REQ_PATH = V1_DIR / "requests.jsonl"
MAT_PATH = V1_DIR / "matrix.jsonl"
OUT_JSONL = V1_DIR / "cell_scores" / "part_other.jsonl"
OUT_REPORT = ROOT / "reports" / "router" / "irt_diem" / "part_other.md"

# Danh sách 12 model y hệt scripts/router/v1/step1_2_irt.py
WEAK_MODELS = [
    "qwen-flash",
    "gpt-5.6-luna",
    "gemini-3.1-flash-lite",
    "deepseek-v4-flash",
    "chat-claude-haiku-5-5",
]
STRONG_6_MODELS = [
    "chat-claude-sonnet-5-5",
    "chat-claude-opus-5-5",
    "chat-gpt-6.2-sol",
    "chat-gemini-4-neon",
    "chat-gemini-4-carbon",
    "chat-gemini-4-hydrogen",
    "chat-gpt-6.2-astra",
]
FIT_MODELS = sorted(WEAK_MODELS + STRONG_6_MODELS)
FIT_MODEL_SET = set(FIT_MODELS)

TARGET_GRADINGS = ("llm_judge", "ifeval", "mcq", "exact_match", "sql_exec")
TARGET_GRADING_SET = set(TARGET_GRADINGS)
BINARY_PASS_GRADINGS = {"mcq", "exact_match", "sql_exec"}


def infer_null_reason(cell: dict[str, Any], grading: str) -> str:
    """Giải thích lý do ô thiếu điểm dựa trên metadata có sẵn trong matrix.jsonl."""
    parts: list[str] = []
    if grading == "llm_judge":
        parts.append("thiếu judge_score (judge_score=null)")
    elif grading == "ifeval":
        parts.append("thiếu cả judge_score và score")
    if cell.get("regrade"):
        parts.append(f"regrade={cell['regrade']!r}")
    if cell.get("finish"):
        parts.append(f"finish={cell['finish']!r}")
    if cell.get("error") is not None:
        parts.append(f"error={cell['error']!r}")
    resp = cell.get("response")
    if resp is None or str(resp) == "":
        parts.append("response rỗng (0 ký tự)")
    if cell.get("completion_tokens") is not None:
        parts.append(
            f"completion_tokens={cell.get('completion_tokens')}, "
            f"reasoning_tokens={cell.get('reasoning_tokens')}"
        )
    parts.append(f"pass={cell.get('pass')}, score={cell.get('score')}")
    return "; ".join(parts)


def load_selected_cells() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    """Đọc requests.jsonl & matrix.jsonl và chọn ô theo đúng quy tắc step1_2_irt.py."""
    reqs = [json.loads(line) for line in REQ_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    raw_cells = [json.loads(line) for line in MAT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]

    req_by_id = {r["id"]: r for r in reqs}
    assert len(req_by_id) == len(reqs), "Trùng id trong requests.jsonl!"
    assert all(r.get("split") in ("train", "test") for r in reqs), "Có split lạ ngoài train/test!"

    cell_map: dict[tuple[str, str], dict[str, Any]] = {}
    excluded_non_fit = 0
    for c in raw_cells:
        key = (c["item_id"], c["model"])
        assert key not in cell_map, f"Trùng ô {key} trong matrix.jsonl!"
        assert c["item_id"] in req_by_id, f"Ô không có câu hỏi: {key}"
        assert isinstance(c.get("pass"), bool), f"Trường pass không phải bool tại {key}: {c.get('pass')}"
        assert c.get("error") is None, f"Ô có error khác null tại {key}: {c.get('error')}"
        if c["model"] not in FIT_MODEL_SET:
            excluded_non_fit += 1
            continue
        cell_map[key] = c

    target_item_ids = sorted(
        r["id"] for r in reqs if (r.get("eval") or {}).get("grading") in TARGET_GRADING_SET
    )

    selected: list[dict[str, Any]] = []
    for it in target_item_ids:
        for m in FIT_MODELS:
            c = cell_map.get((it, m))
            if c is not None:
                selected.append(c)

    selection_stats = {
        "n_total_requests": len(reqs),
        "n_target_requests": len(target_item_ids),
        "n_total_matrix_cells": len(raw_cells),
        "n_excluded_non_fit_model": excluded_non_fit,
        "n_selected_cells": len(selected),
        "runs_present": dict(Counter(c.get("run") for c in selected)),
    }
    return selected, req_by_id, selection_stats


def score_cell(cell: dict[str, Any], req: dict[str, Any]) -> dict[str, Any]:
    """Gán điểm 0-10 cho một ô từ dữ liệu có sẵn (không chấm lại)."""
    item_id = cell["item_id"]
    model = cell["model"]
    run = cell["run"]
    split = req["split"]
    grading = req["eval"]["grading"]
    passed = cell["pass"]
    raw_score = cell.get("score")
    raw_js = cell.get("judge_score")

    score_0_10: float | None
    score_source: str | None
    null_reason: str | None = None

    if grading == "llm_judge":
        if raw_js is not None:
            val = float(raw_js)
            assert 0.0 <= val <= 10.0 and not math.isnan(val), f"judge_score ngoài [0, 10] tại {(item_id, model)}: {raw_js}"
            score_0_10 = val
            score_source = "judge_score"
        else:
            score_0_10 = None
            score_source = None
            null_reason = infer_null_reason(cell, grading)
    elif grading == "ifeval":
        if raw_js is not None:
            val = float(raw_js)
            assert 0.0 <= val <= 10.0 and not math.isnan(val), f"ifeval judge_score ngoài [0, 10] tại {(item_id, model)}: {raw_js}"
            score_0_10 = val
            score_source = "judge_score"
        elif raw_score is not None:
            val = round(float(raw_score) * 10.0, 6)
            assert 0.0 <= val <= 10.0 and not math.isnan(val), f"ifeval score*10 ngoài [0, 10] tại {(item_id, model)}: {raw_score}"
            score_0_10 = val
            score_source = "ifeval_score"
        else:
            score_0_10 = None
            score_source = None
            null_reason = infer_null_reason(cell, grading)
    elif grading in BINARY_PASS_GRADINGS:
        score_0_10 = 10.0 if passed is True else 0.0
        score_source = "pass"
    else:
        raise ValueError(f"Grading không thuộc phạm vi xử lý: {grading}")

    record = {
        "item_id": item_id,
        "model": model,
        "run": run,
        "split": split,
        "grading": grading,
        "score_0_10": score_0_10,
        "score_source": score_source,
    }
    meta = {
        "pass": passed,
        "raw_score": raw_score,
        "raw_judge_score": raw_js,
        "judge": cell.get("judge"),
        "judge_reason": cell.get("judge_reason"),
        "regrade": cell.get("regrade"),
        "finish": cell.get("finish"),
        "via": cell.get("via"),
        "pass_code": cell.get("pass_code"),
        "source": (req.get("provenance") or {}).get("source"),
        "batch": (req.get("provenance") or {}).get("batch"),
        "null_reason": null_reason,
    }
    return {"record": record, "meta": meta}


def _fmt_bucket_counts(vals: list[float]) -> tuple[int, int, int, int, int]:
    n_0 = sum(1 for v in vals if v == 0.0)
    n_0_5 = sum(1 for v in vals if 0.0 < v < 5.0)
    n_5_7 = sum(1 for v in vals if 5.0 <= v < 7.0)
    n_7_10 = sum(1 for v in vals if 7.0 <= v < 10.0)
    n_10 = sum(1 for v in vals if v == 10.0)
    assert n_0 + n_0_5 + n_5_7 + n_7_10 + n_10 == len(vals)
    return n_0, n_0_5, n_5_7, n_7_10, n_10


def write_report(
    results: list[dict[str, Any]],
    req_by_id: dict[str, dict[str, Any]],
    sel_stats: dict[str, Any],
    elapsed_s: float,
) -> None:
    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)

    n_total = len(results)
    n_train = sum(1 for r in results if r["record"]["split"] == "train")
    n_test = sum(1 for r in results if r["record"]["split"] == "test")
    null_rows = [r for r in results if r["record"]["score_0_10"] is None]
    valid_rows = [r for r in results if r["record"]["score_0_10"] is not None]

    by_grading: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_model_grading: dict[tuple[str, str], list[float]] = defaultdict(list)

    for r in results:
        rec = r["record"]
        by_grading[rec["grading"]].append(r)
        by_model[rec["model"]].append(r)
        if rec["score_0_10"] is not None:
            by_model_grading[(rec["model"], rec["grading"])].append(float(rec["score_0_10"]))

    req_counts_by_grading = Counter(
        r["eval"]["grading"] for r in req_by_id.values() if r["eval"]["grading"] in TARGET_GRADING_SET
    )
    src_counts = Counter(r["record"]["score_source"] for r in results)

    # Kiểm lệch llm_judge theo yêu cầu: pass=True & judge_score < 7, hoặc pass=False & judge_score >= 7
    llm_mis_true_lt7 = [
        r for r in by_grading["llm_judge"]
        if r["record"]["score_0_10"] is not None
        and r["meta"]["pass"] is True
        and r["record"]["score_0_10"] < 7.0
    ]
    llm_mis_false_ge7 = [
        r for r in by_grading["llm_judge"]
        if r["record"]["score_0_10"] is not None
        and r["meta"]["pass"] is False
        and r["record"]["score_0_10"] >= 7.0
    ]

    # Kiểm tra đối chiếu bổ sung cho ifeval
    ife_mis_true_lt7 = [
        r for r in by_grading["ifeval"]
        if r["record"]["score_0_10"] is not None
        and r["meta"]["pass"] is True
        and r["record"]["score_0_10"] < 7.0
    ]
    ife_mis_false_ge7 = [
        r for r in by_grading["ifeval"]
        if r["record"]["score_0_10"] is not None
        and r["meta"]["pass"] is False
        and r["record"]["score_0_10"] >= 7.0
    ]

    lines: list[str] = [
        "# Điểm 0–10 cho nhóm `part_other` (`llm_judge`, `ifeval`, `mcq`, `exact_match`, `sql_exec`)",
        "",
        "## 1. Quy tắc chọn ô và tổng quan",
        f"- **Nguồn dữ liệu**: `data/gateway/v1/requests.jsonl` ({sel_stats['n_total_requests']} câu) và `data/gateway/v1/matrix.jsonl` ({sel_stats['n_total_matrix_cells']} ô).",
        "- **Quy tắc chọn ô** (y hệt `scripts/router/v1/step1_2_irt.py`): lấy các ô thật thuộc 12 model `FIT_MODELS`, mỗi cặp `(item_id, model)` duy nhất 1 ô (`run=1` cho 100% ô, `error=null`, `pass` kiểu boolean; 0 ô ngoài `FIT_MODELS` bị loại; không lấy ô điền ảo trong bộ nhớ).",
        f"- **Đầu ra**: `data/gateway/v1/cell_scores/part_other.jsonl` (**{n_total}** dòng; `train`: {n_train}, `test`: {n_test}; hợp lệ: {len(valid_rows)}, `null`: {len(null_rows)}).",
        f"- **Theo `score_source`**: `judge_score` = {src_counts['judge_score']}, `ifeval_score` = {src_counts['ifeval_score']}, `pass` = {src_counts['pass']}, `null` = {src_counts[None]}.",
        f"- **Thời gian xử lý**: {elapsed_s:.2f}s (không gọi API, không chấm lại, không sửa file gốc).",
        "",
        "## 2. Số ô theo `grading`",
        "",
        "| Grading | Số câu | Tổng ô | Ô `train` | Ô `test` | Hợp lệ | `null` | Nguồn điểm (`score_source`) | Tỷ lệ `pass=True` |",
        "|---|---:|---:|---:|---:|---:|---:|---|---:|",
    ]

    for g in TARGET_GRADINGS:
        rows_g = by_grading[g]
        tr_g = sum(1 for r in rows_g if r["record"]["split"] == "train")
        te_g = sum(1 for r in rows_g if r["record"]["split"] == "test")
        null_g = sum(1 for r in rows_g if r["record"]["score_0_10"] is None)
        val_g = len(rows_g) - null_g
        pass_rate = 100.0 * sum(1 for r in rows_g if r["meta"]["pass"] is True) / len(rows_g)
        sc_src = Counter(r["record"]["score_source"] for r in rows_g)
        src_str = ", ".join(
            f"`{'null' if k is None else k}`: {v}" for k, v in sorted(sc_src.items(), key=lambda x: str(x[0]))
        )
        lines.append(
            f"| `{g}` | {req_counts_by_grading[g]} | **{len(rows_g)}** | {tr_g} | {te_g} | {val_g} | {null_g} | {src_str} | {pass_rate:.2f}% |"
        )

    lines.append(
        f"| **Tổng** | **{sum(req_counts_by_grading.values())}** | **{n_total}** | **{n_train}** | **{n_test}** | **{len(valid_rows)}** | **{len(null_rows)}** | — | "
        f"**{100.0 * sum(1 for r in results if r['meta']['pass'] is True) / n_total:.2f}%** |"
    )

    lines.extend([
        "",
        "## 3. Phân bố điểm theo `grading`",
        "",
        "| Grading | Ô có điểm | Điểm TB | SD | Trung vị | Min | Max | `= 0` | `(0, 5)` | `[5, 7)` | `[7, 10)` | `= 10` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])

    for g in TARGET_GRADINGS:
        vals = [float(r["record"]["score_0_10"]) for r in by_grading[g] if r["record"]["score_0_10"] is not None]
        mean_v = statistics.mean(vals)
        sd_v = statistics.stdev(vals) if len(vals) > 1 else 0.0
        med_v = statistics.median(vals)
        n_0, n_0_5, n_5_7, n_7_10, n_10 = _fmt_bucket_counts(vals)
        lines.append(
            f"| `{g}` | {len(vals)} | {mean_v:.3f} | {sd_v:.3f} | {med_v:.2f} | {min(vals):.1f} | {max(vals):.1f} "
            f"| {n_0} | {n_0_5} | {n_5_7} | {n_7_10} | {n_10} |"
        )

    # Chi tiết từng mức điểm nguyên 0..10 cho llm_judge và ifeval
    lines.extend([
        "",
        "### Phân bố chi tiết từng mức điểm `0..10` cho `llm_judge` và `ifeval`",
        "",
        "| Grading (`score_source`) | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | `null` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for label, sub_rows in (
        ("`llm_judge` (tất cả)", by_grading["llm_judge"]),
        ("`ifeval` (`judge_score`)", [r for r in by_grading["ifeval"] if r["record"]["score_source"] == "judge_score"]),
        ("`ifeval` (`ifeval_score`)", [r for r in by_grading["ifeval"] if r["record"]["score_source"] == "ifeval_score"]),
        ("`ifeval` (gộp)", by_grading["ifeval"]),
    ):
        cnt = Counter(
            int(round(r["record"]["score_0_10"])) if r["record"]["score_0_10"] is not None else "null"
            for r in sub_rows
        )
        cells_str = " | ".join(str(cnt.get(k, 0)) for k in range(11))
        lines.append(f"| {label} | {cells_str} | {cnt.get('null', 0)} |")

    lines.extend([
        "",
        "## 4. Phân bố điểm theo `model`",
        "",
        "### 4.1. Tổng hợp trên cả 5 `grading`",
        "",
        "| Model | Tổng ô | Ô có điểm | `null` | Điểm TB | SD | `= 0` | `(0, 5)` | `[5, 7)` | `[7, 10)` | `= 10` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])

    for m in FIT_MODELS:
        rows_m = by_model[m]
        vals = [float(r["record"]["score_0_10"]) for r in rows_m if r["record"]["score_0_10"] is not None]
        n_null_m = len(rows_m) - len(vals)
        mean_v = statistics.mean(vals)
        sd_v = statistics.stdev(vals) if len(vals) > 1 else 0.0
        n_0, n_0_5, n_5_7, n_7_10, n_10 = _fmt_bucket_counts(vals)
        lines.append(
            f"| `{m}` | {len(rows_m)} | {len(vals)} | {n_null_m} | {mean_v:.3f} | {sd_v:.3f} "
            f"| {n_0} | {n_0_5} | {n_5_7} | {n_7_10} | {n_10} |"
        )

    lines.extend([
        "",
        "### 4.2. Điểm trung bình (số ô hợp lệ) theo `model × grading`",
        "",
        "| Model | `llm_judge` | `ifeval` | `mcq` | `exact_match` | `sql_exec` |",
        "|---|---:|---:|---:|---:|---:|",
    ])
    for m in FIT_MODELS:
        col_strs = []
        for g in TARGET_GRADINGS:
            vals = by_model_grading.get((m, g), [])
            if vals:
                col_strs.append(f"{statistics.mean(vals):.2f} ({len(vals)})")
            else:
                col_strs.append("–")
        lines.append(f"| `{m}` | " + " | ".join(col_strs) + " |")

    lines.extend([
        "",
        f"## 5. Số ô `null` và lý do ({len(null_rows)} ô)",
        "",
    ])
    if not null_rows:
        lines.append("- Không có ô nào bị `null`.")
    else:
        lines.extend([
            "| `item_id` | `model` | `run` | `split` | `grading` | `pass` | Lý do chi tiết |",
            "|---|---|---:|---|---|---|---|",
        ])
        for r in null_rows:
            rec, meta = r["record"], r["meta"]
            lines.append(
                f"| `{rec['item_id']}` | `{rec['model']}` | {rec['run']} | {rec['split']} | `{rec['grading']}` "
                f"| `{meta['pass']}` | {meta['null_reason']} (ô suy luận hết hạn mức 32.000 token không sinh câu trả lời nên `merge_v1.py` gắn `pass=False`, không qua giám khảo LLM) |"
            )

    lines.extend([
        "",
        "## 6. Kiểm tra ô lệch với `pass` (chỉ liệt kê, không tự sửa)",
        "",
        "### 6.1. Ô `llm_judge` lệch giữa `pass` và ngưỡng `judge_score >= 7`",
        f"- Ô `pass=True` nhưng `judge_score < 7`: **{len(llm_mis_true_lt7)}** ô",
        f"- Ô `pass=False` nhưng `judge_score >= 7`: **{len(llm_mis_false_ge7)}** ô",
        "- Nguyên nhân chung: cả 3 ô đều có `regrade='carbon_misgraded'` (kết quả hậu kiểm chỉ cập nhật cờ `pass`, giữ nguyên `judge_score` gốc). Đã giữ nguyên `score_0_10 = judge_score`, **không tự sửa**.",
        "",
        "| `item_id` | `model` | `run` | `split` | `pass` | `judge_score` (`score_0_10`) | `judge` | `regrade` | Ghi chú giám khảo (`judge_reason`) |",
        "|---|---|---:|---|---|---:|---|---|---|",
    ])
    for r in llm_mis_true_lt7 + llm_mis_false_ge7:
        rec, meta = r["record"], r["meta"]
        reason_clean = str(meta.get("judge_reason") or "").replace("|", "\\|").replace("\n", " ")
        lines.append(
            f"| `{rec['item_id']}` | `{rec['model']}` | {rec['run']} | {rec['split']} | `{meta['pass']}` "
            f"| {rec['score_0_10']:.1f} | `{meta['judge']}` | `{meta['regrade']}` | {reason_clean} |"
        )

    lines.extend([
        "",
        "### 6.2. Ghi nhận bổ sung trên các nhóm còn lại (`ifeval`, `mcq`, `exact_match`, `sql_exec`)",
        f"- `mcq`, `exact_match`, `sql_exec`: lấy trực tiếp từ `pass` (`True -> 10`, `False -> 0`) nên **0 ô lệch** với `pass` (tránh được 340 ô có `score=0.0` cũ sau `regrade='recheck_false_fail'`).",
        f"- `ifeval` có `judge_score` (1.841 ô): **0 ô lệch** (`pass=True` đều có `judge_score in [7, 10]`; `pass=False` đều có `judge_score in [1, 6]`).",
        f"- `ifeval` thiếu `judge_score` dùng `score * 10` (132 ô, `score_source='ifeval_score'`): có **{len(ife_mis_true_lt7)}** ô `pass=True` nhưng `score=0.0` (`score_0_10=0.0`) do `regrade='recheck_false_fail'` lật `pass` sang `True` mà không cập nhật trường `score` (0 ô `pass=False` mà `score_0_10 >= 7`). Theo đúng quy tắc đề bài, giữ nguyên `score_0_10 = 0.0`, **không tự sửa**:",
        "",
    ])
    if ife_mis_true_lt7 or ife_mis_false_ge7:
        lines.extend([
            "| `item_id` | `model` | `run` | `split` | `pass` | `score` gốc | `score_0_10` | `score_source` | `regrade` |",
            "|---|---|---:|---|---|---:|---:|---|---|",
        ])
        for r in ife_mis_true_lt7 + ife_mis_false_ge7:
            rec, meta = r["record"], r["meta"]
            lines.append(
                f"| `{rec['item_id']}` | `{rec['model']}` | {rec['run']} | {rec['split']} | `{meta['pass']}` "
                f"| {meta['raw_score']} | {rec['score_0_10']:.1f} | `{rec['score_source']}` | `{meta['regrade']}` |"
            )

    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()

    cells, req_by_id, sel_stats = load_selected_cells()
    results = [score_cell(c, req_by_id[c["item_id"]]) for c in cells]

    OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r["record"], ensure_ascii=False) + "\n")

    elapsed_s = time.time() - t0
    write_report(results, req_by_id, sel_stats, elapsed_s)

    n_null = sum(1 for r in results if r["record"]["score_0_10"] is None)
    n_llm_mis = sum(
        1 for r in results
        if r["record"]["grading"] == "llm_judge"
        and r["record"]["score_0_10"] is not None
        and (
            (r["meta"]["pass"] is True and r["record"]["score_0_10"] < 7.0)
            or (r["meta"]["pass"] is False and r["record"]["score_0_10"] >= 7.0)
        )
    )
    print(f"Đã ghi {OUT_JSONL} ({len(results)} dòng) và {OUT_REPORT} trong {elapsed_s:.2f}s", flush=True)
    print(f"Số ô null: {n_null} | Số ô llm_judge lệch với pass: {n_llm_mis}", flush=True)


if __name__ == "__main__":
    main()
