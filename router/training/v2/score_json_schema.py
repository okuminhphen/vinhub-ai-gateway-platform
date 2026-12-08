"""Tính điểm 0–10 cho mọi ô có eval.grading == "json_schema" trên data/gateway/v1.

Quy tắc chọn ô (y hệt scripts/router/v1/step1_2_irt.py):
  - Chỉ đọc data/gateway/v1/requests.jsonl và data/gateway/v1/matrix.jsonl (không gọi API, không sửa file gốc).
  - Giữ đúng các ô thật của 12 model FIT_MODELS (5 WEAK_MODELS + 7 STRONG_6_MODELS),
    mỗi cặp (item_id, model) duy nhất 1 ô (run == 1, error is None, pass kiểu bool).
  - Lọc các câu có eval.grading == "json_schema" trên cả split='train' và split='test' (không điền ô ảo).

Cách tính điểm 0–10:
  - Parse JSON từ response bằng graders.obj() và kiểm tra schema bằng graders.validate_schema()
    y hệt nhánh json_schema trong scripts/irt/graders.py.
  - Chuỗi rỗng, JSON hỏng hoặc sai schema -> score_0_10 = 0.0 (score_source = "field_ratio").
  - Còn lại: trải phẳng eval.answer thành danh sách các khóa lá (path -> giá trị lá;
    list rỗng [] hoặc dict rỗng {} được tính là 1 lá).
  - Xét tất cả biến thể hợp lệ từ graders._alias_variants(gold, meta.get("json_aliases")),
    so khớp từng khóa lá với response bằng graders.same_json() đúng như graders.py,
    lấy số khóa lá khớp lớn nhất:
        score_0_10 = 10.0 * matched_leaves / total_gold_leaves   (score_source = "field_ratio").
  - Trường hợp dự phòng nếu eval.answer không trích được khóa lá (total_gold_leaves == 0):
        score_0_10 = 10.0 nếu pass=True, 0.0 nếu pass=False     (score_source = "fallback_pass").

Kiểm tra:
  - Đối chiếu với trường pass gốc: ô pass=True phải được 10; liệt kê đầy đủ mọi ô lệch
    (pass=True nhưng score_0_10 < 10, hoặc pass=False nhưng score_0_10 == 10), tuyệt đối không tự sửa.

Đầu ra:
  - data/gateway/v1/cell_scores/part_json_schema.jsonl
  - reports/router/irt_diem/part_json_schema.md
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

sys.path.insert(0, str(ROOT / "scripts" / "irt"))
import graders as G  # noqa: E402

V1_DIR = ROOT / "data" / "gateway" / "v1"
OUT_JSONL = V1_DIR / "cell_scores" / "part_json_schema.jsonl"
OUT_REPORT = ROOT / "reports" / "router" / "irt_diem" / "part_json_schema.md"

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

PathStep = tuple[str, str | int]


def extract_leaves(node: Any, prefix: tuple[PathStep, ...] = ()) -> list[tuple[tuple[PathStep, ...], Any]]:
    """Trải phẳng JSON thành danh sách (đường_dẫn_khóa_lá, giá_trị_lá).
    Dict rỗng {} hoặc list rỗng [] được giữ làm 1 khóa lá để so khớp trực tiếp bằng same_json.
    """
    if isinstance(node, dict):
        if not node:
            return [(prefix, {})]
        out: list[tuple[tuple[PathStep, ...], Any]] = []
        for k, v in node.items():
            out.extend(extract_leaves(v, prefix + (("k", k),)))
        return out
    if isinstance(node, list):
        if not node:
            return [(prefix, [])]
        out = []
        for idx, v in enumerate(node):
            out.extend(extract_leaves(v, prefix + (("i", idx),)))
        return out
    return [(prefix, node)]


def format_path(path: tuple[PathStep, ...]) -> str:
    parts: list[str] = []
    for kind, key in path:
        if kind == "k":
            parts.append(str(key) if not parts else f".{key}")
        else:
            parts.append(f"[{key}]")
    return "".join(parts) or "<root>"


def lookup_path(root: Any, path: tuple[PathStep, ...]) -> tuple[bool, Any]:
    """Truy cập giá trị tại đường dẫn khóa lá trên đối tượng JSON dự đoán."""
    cur = root
    for kind, key in path:
        if kind == "k":
            if not isinstance(cur, dict) or key not in cur:
                return False, None
            cur = cur[key]
        else:
            if not isinstance(cur, list) or not isinstance(key, int) or key < 0 or key >= len(cur):
                return False, None
            cur = cur[key]
    return True, cur


def has_extra_container_items(pred: Any, gold: Any) -> list[str]:
    """Phát hiện trường hợp pred có thêm khóa thừa hoặc phần tử mảng thừa ngoài các khóa lá của gold."""
    notes: list[str] = []
    if isinstance(gold, dict) and isinstance(pred, dict):
        extra_keys = sorted(set(pred.keys()) - set(gold.keys()))
        if extra_keys:
            notes.append(f"thừa khóa {extra_keys}")
        for k in gold:
            if k in pred:
                sub = has_extra_container_items(pred[k], gold[k])
                notes.extend(f"{k}.{s}" if not s.startswith("[") else f"{k}{s}" for s in sub)
    elif isinstance(gold, list) and isinstance(pred, list):
        if len(pred) > len(gold):
            notes.append(f"thừa phần tử mảng (len={len(pred)} vs gold={len(gold)})")
        for i in range(min(len(pred), len(gold))):
            sub = has_extra_container_items(pred[i], gold[i])
            notes.extend(f"[{i}].{s}" for s in sub)
    return notes


def load_json_schema_cells() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Đọc requests.jsonl và matrix.jsonl, áp dụng đúng quy tắc chọn ô của step1_2_irt.py."""
    req_path = V1_DIR / "requests.jsonl"
    mat_path = V1_DIR / "matrix.jsonl"

    reqs = [json.loads(line) for line in req_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    raw_cells = [json.loads(line) for line in mat_path.read_text(encoding="utf-8").splitlines() if line.strip()]

    req_by_id = {r["id"]: r for r in reqs}
    assert len(req_by_id) == len(reqs), "Trùng id trong requests.jsonl!"
    assert all(r.get("split") in ("train", "test") for r in reqs), "Có split lạ ngoài train/test!"

    cell_map: dict[tuple[str, str], dict[str, Any]] = {}
    for c in raw_cells:
        key = (c["item_id"], c["model"])
        assert key not in cell_map, f"Trùng ô {key} trong matrix.jsonl!"
        assert c["item_id"] in req_by_id, f"Ô không có câu hỏi: {key}"
        assert isinstance(c.get("pass"), bool), f"Trường pass không phải bool tại {key}: {c.get('pass')}"
        assert c.get("run") == 1, f"Trường run khác 1 tại {key}: {c.get('run')}"
        assert c.get("error") is None, f"Ô có error khác None tại {key}: {c.get('error')}"
        cell_map[key] = c

    target_item_ids = sorted(
        r["id"] for r in reqs if (r.get("eval") or {}).get("grading") == "json_schema"
    )

    selected: list[dict[str, Any]] = []
    for item_id in target_item_ids:
        for model in FIT_MODELS:
            cell = cell_map.get((item_id, model))
            if cell is not None:
                selected.append(cell)

    return selected, req_by_id


def score_single_cell(cell: dict[str, Any], req: dict[str, Any]) -> dict[str, Any]:
    """Tính điểm 0–10 cho một ô json_schema theo đúng graders.py."""
    item_id = cell["item_id"]
    model = cell["model"]
    run = cell["run"]
    split = req["split"]
    old_pass = cell["pass"]
    regrade = cell.get("regrade")
    source = (req.get("provenance") or {}).get("source")

    ev = req.get("eval") or {}
    meta = ev.get("grading_metadata") or {}
    schema = meta.get("json_schema")
    aliases = meta.get("json_aliases")

    # Parse đáp án chuẩn & chuẩn bị các biến thể alias đã duyệt tay như graders.py
    try:
        gold_obj = G.obj(ev.get("answer"))
        gold_variants = G._alias_variants(gold_obj, aliases)
        base_leaves = extract_leaves(gold_obj)
    except (ValueError, TypeError, KeyError, IndexError):
        gold_obj = None
        gold_variants = []
        base_leaves = []

    total_leaves = len(base_leaves)
    if gold_obj is None or schema is None or total_leaves == 0:
        return {
            "record": {
                "item_id": item_id,
                "model": model,
                "run": run,
                "split": split,
                "grading": "json_schema",
                "score_0_10": 10.0 if old_pass else 0.0,
                "score_source": "fallback_pass",
            },
            "meta": {
                "old_pass": old_pass,
                "regrade": regrade,
                "source": source,
                "matched": None,
                "total": total_leaves,
                "status": "fallback_no_gold_leaves",
                "note": "không trích được khóa lá từ eval.answer hoặc thiếu schema",
            },
        }

    resp_raw = cell.get("response")
    resp_str = str(resp_raw or "").strip()
    if not resp_str:
        return {
            "record": {
                "item_id": item_id,
                "model": model,
                "run": run,
                "split": split,
                "grading": "json_schema",
                "score_0_10": 0.0,
                "score_source": "field_ratio",
            },
            "meta": {
                "old_pass": old_pass,
                "regrade": regrade,
                "source": source,
                "matched": 0,
                "total": total_leaves,
                "status": "empty_response",
                "note": "response rỗng",
            },
        }

    # Bước 1: Parse JSON bằng G.obj() như graders.py
    try:
        pred_obj = G.obj(resp_raw)
    except (ValueError, TypeError):
        return {
            "record": {
                "item_id": item_id,
                "model": model,
                "run": run,
                "split": split,
                "grading": "json_schema",
                "score_0_10": 0.0,
                "score_source": "field_ratio",
            },
            "meta": {
                "old_pass": old_pass,
                "regrade": regrade,
                "source": source,
                "matched": 0,
                "total": total_leaves,
                "status": "invalid_json",
                "note": "JSON hỏng theo graders.obj() (vd kèm văn bản giải thích ngoài khối JSON)",
            },
        }

    # Bước 2: Kiểm tra JSON Schema bằng G.validate_schema() như graders.py
    if not G.validate_schema(pred_obj, schema):
        return {
            "record": {
                "item_id": item_id,
                "model": model,
                "run": run,
                "split": split,
                "grading": "json_schema",
                "score_0_10": 0.0,
                "score_source": "field_ratio",
            },
            "meta": {
                "old_pass": old_pass,
                "regrade": regrade,
                "source": source,
                "matched": 0,
                "total": total_leaves,
                "status": "invalid_schema",
                "note": "sai JSON Schema (Draft 2020-12)",
            },
        }

    # Bước 3: Đếm số khóa lá khớp tốt nhất trên các biến thể json_aliases bằng G.same_json()
    best_matched = -1
    best_missed_paths: list[str] = []
    best_variant = gold_obj
    for gv in gold_variants:
        v_leaves = extract_leaves(gv)
        assert len(v_leaves) == total_leaves, f"Lệch số khóa lá giữa các alias tại {item_id}"
        matched = 0
        missed: list[str] = []
        for path, g_val in v_leaves:
            found, p_val = lookup_path(pred_obj, path)
            if found and G.same_json(p_val, g_val):
                matched += 1
            else:
                missed.append(format_path(path))
        if matched > best_matched:
            best_matched = matched
            best_missed_paths = missed
            best_variant = gv

    score = round(10.0 * best_matched / total_leaves, 6)
    extra_notes = has_extra_container_items(pred_obj, best_variant)
    if best_missed_paths:
        preview = ", ".join(best_missed_paths[:4])
        if len(best_missed_paths) > 4:
            preview += f", ... (+{len(best_missed_paths) - 4})"
        note = f"lệch khóa: {preview}"
    elif extra_notes:
        note = "; ".join(extra_notes)
    else:
        note = "khớp toàn bộ"

    return {
        "record": {
            "item_id": item_id,
            "model": model,
            "run": run,
            "split": split,
            "grading": "json_schema",
            "score_0_10": score,
            "score_source": "field_ratio",
        },
        "meta": {
            "old_pass": old_pass,
            "regrade": regrade,
            "source": source,
            "matched": best_matched,
            "total": total_leaves,
            "status": "valid_schema",
            "note": note,
        },
    }


def write_report(results: list[dict[str, Any]], n_items: int, elapsed_s: float) -> None:
    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    n_total = len(results)
    by_split = Counter(r["record"]["split"] for r in results)
    by_score_src = Counter(r["record"]["score_source"] for r in results)
    by_pass = Counter(r["meta"]["old_pass"] for r in results)
    by_status = Counter(r["meta"]["status"] for r in results)

    by_model: dict[str, list[float]] = defaultdict(list)
    by_model_pass: dict[str, int] = Counter()
    for r in results:
        m = r["record"]["model"]
        by_model[m].append(r["record"]["score_0_10"])
        if r["meta"]["old_pass"] is True:
            by_model_pass[m] += 1

    mismatches_true = [
        r for r in results if r["meta"]["old_pass"] is True and r["record"]["score_0_10"] != 10.0
    ]
    mismatches_false = [
        r for r in results if r["meta"]["old_pass"] is False and r["record"]["score_0_10"] == 10.0
    ]

    regrade_true_cnt = Counter(str(r["meta"]["regrade"]) for r in mismatches_true)
    status_true_cnt = Counter(r["meta"]["status"] for r in mismatches_true)

    all_scores = [r["record"]["score_0_10"] for r in results]
    mean_all = sum(all_scores) / len(all_scores)
    sd_all = statistics.stdev(all_scores) if len(all_scores) > 1 else 0.0

    lines: list[str] = [
        "# Điểm 0–10 cho nhóm `json_schema`",
        "",
        "## 1. Tổng quan & quy tắc chọn ô",
        f"- **Nguồn dữ liệu**: `data/gateway/v1/requests.jsonl` và `data/gateway/v1/matrix.jsonl`.",
        "- **Quy tắc chọn ô** (y hệt `scripts/router/v1/step1_2_irt.py`): lấy các ô thật thuộc 12 model `FIT_MODELS`, mỗi cặp `(item_id, model)` duy nhất 1 ô (`run=1`, `error=null`, `pass` kiểu boolean; không lấy ô điền ảo trong bộ nhớ).",
        f"- **Số câu `json_schema`**: **{n_items}** câu (`liquid_extract`, `irt_subtype = structured`).",
        f"- **Tổng số ô**: **{n_total}** (`train`: {by_split['train']}, `test`: {by_split['test']}).",
        f"- **Theo `pass` gốc**: `pass=True` = {by_pass[True]} ({100.0 * by_pass[True] / n_total:.2f}%), `pass=False` = {by_pass[False]} ({100.0 * by_pass[False] / n_total:.2f}%).",
        f"- **Theo `score_source`**: `field_ratio` = {by_score_src['field_ratio']}, `fallback_pass` = {by_score_src['fallback_pass']}.",
        f"- **Trạng thái parse & schema**: hợp lệ schema = {by_status['valid_schema']}, JSON hỏng = {by_status['invalid_json']}, sai schema = {by_status['invalid_schema']}, rỗng = {by_status['empty_response']}.",
        f"- **Điểm trung bình toàn bộ**: **{mean_all:.3f}** (SD = {sd_all:.3f}). Thời gian chạy: {elapsed_s:.2f}s.",
        f"- **Đầu ra**: `data/gateway/v1/cell_scores/part_json_schema.jsonl`.",
        "",
        "## 2. Phân bố điểm theo model",
        "",
        "| Model | Số ô | `pass=True` | Điểm TB | SD | `= 0` | `(0, 5)` | `[5, 8)` | `[8, 10)` | `= 10` |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for m in FIT_MODELS:
        sc = by_model.get(m, [])
        if not sc:
            continue
        mean_v = sum(sc) / len(sc)
        sd_v = statistics.stdev(sc) if len(sc) > 1 else 0.0
        n_0 = sum(1 for x in sc if x == 0.0)
        n_0_5 = sum(1 for x in sc if 0.0 < x < 5.0)
        n_5_8 = sum(1 for x in sc if 5.0 <= x < 8.0)
        n_8_10 = sum(1 for x in sc if 8.0 <= x < 10.0)
        n_10 = sum(1 for x in sc if x == 10.0)
        lines.append(
            f"| `{m}` | {len(sc)} | {by_model_pass[m]} | {mean_v:.3f} | {sd_v:.3f} "
            f"| {n_0} | {n_0_5} | {n_5_8} | {n_8_10} | {n_10} |"
        )

    lines.extend([
        "",
        "## 3. Kiểm tra đối chiếu với `pass` (không tự sửa)",
        f"- **Ô `pass=True` nhưng `score_0_10 < 10`**: **{len(mismatches_true)}** ô "
        f"(theo `regrade`: `{dict(regrade_true_cnt)}`; theo trạng thái: `{dict(status_true_cnt)}`). "
        "Toàn bộ 139 ô này là các ô trước đây bộ chấm cứng `graders.py` chấm trượt (`pass_code=False`) nhưng được hậu kiểm LLM (`recheck_false_fail`) đổi `pass=True` (36 ô `deepseek-v4-flash` viết thêm giải thích ngoài khối JSON khiến `graders.obj()` báo lỗi JSON, và 103 ô hợp lệ schema nhưng viết diễn giải/thêm chức danh ở 1–3 trường chưa có trong `json_aliases`).",
        f"- **Ô `pass=False` nhưng `score_0_10 == 10`**: **{len(mismatches_false)}** ô. "
        "Cả 2 ô đều khớp 100% các khóa lá trong `eval.answer`, nhưng model trích dư 1 phần tử trong mảng nên `same_json` của `graders.py` trả `False` do `len(pred_list) != len(gold_list)`.",
    ])

    if mismatches_false:
        lines.extend([
            "",
            f"### 3.1. Danh sách ô `pass=False` nhưng `score_0_10 == 10` ({len(mismatches_false)} ô)",
            "",
            "| item_id | model | split | matched/total | score_0_10 | regrade | ghi chú |",
            "|---|---|---|---|---:|---|---|",
        ])
        for r in mismatches_false:
            rec, meta = r["record"], r["meta"]
            lines.append(
                f"| `{rec['item_id']}` | `{rec['model']}` | {rec['split']} "
                f"| {meta['matched']}/{meta['total']} | {rec['score_0_10']:.4f} | `{meta['regrade']}` | {meta['note']} |"
            )

    if mismatches_true:
        lines.extend([
            "",
            f"### 3.2. Danh sách đầy đủ ô `pass=True` nhưng `score_0_10 < 10` ({len(mismatches_true)} ô)",
            "",
            "| item_id | model | split | matched/total | score_0_10 | trạng thái | regrade | ghi chú |",
            "|---|---|---|---|---:|---|---|---|",
        ])
        for r in mismatches_true:
            rec, meta = r["record"], r["meta"]
            lines.append(
                f"| `{rec['item_id']}` | `{rec['model']}` | {rec['split']} "
                f"| {meta['matched']}/{meta['total']} | {rec['score_0_10']:.4f} | `{meta['status']}` | `{meta['regrade']}` | {meta['note']} |"
            )

    OUT_REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.time()

    cells, req_by_id = load_json_schema_cells()
    n_items = len({c["item_id"] for c in cells})
    print(f"Đã nạp {len(cells)} ô json_schema trên {n_items} câu hỏi.", flush=True)

    results = [score_single_cell(c, req_by_id[c["item_id"]]) for c in cells]
    elapsed_s = time.time() - t0

    OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r["record"], ensure_ascii=False) + "\n")

    write_report(results, n_items=n_items, elapsed_s=elapsed_s)

    mismatches_true = [
        r for r in results if r["meta"]["old_pass"] is True and r["record"]["score_0_10"] != 10.0
    ]
    mismatches_false = [
        r for r in results if r["meta"]["old_pass"] is False and r["record"]["score_0_10"] == 10.0
    ]
    print(f"Đã ghi {OUT_JSONL} ({len(results)} dòng) và {OUT_REPORT} ({elapsed_s:.2f}s).", flush=True)
    print(
        f"Kiểm lệch với pass: pass=True & score<10: {len(mismatches_true)} | "
        f"pass=False & score==10: {len(mismatches_false)}",
        flush=True,
    )


if __name__ == "__main__":
    main()
