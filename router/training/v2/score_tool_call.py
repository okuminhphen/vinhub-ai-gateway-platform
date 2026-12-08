"""Tính điểm 0–10 cho mọi ô có eval.grading == "tool_call" trên data/gateway/v1.

Quy tắc chọn ô (y hệt scripts/router/v1/step1_2_irt.py):
  - Đọc data/gateway/v1/requests.jsonl và data/gateway/v1/matrix.jsonl.
  - Chỉ giữ 12 model trong FIT_MODELS (5 WEAK_MODELS + 7 STRONG_6_MODELS), run == 1,
    không có lỗi excluded_single_turn, trường pass là bool, mỗi cặp (item_id, model) duy nhất.
  - Lọc các câu có eval.grading == "tool_call" (cả split='train' và split='test', không điền ô ảo).

Cách tính điểm 0–10:
  - Trích lời gọi tool giống scripts/irt/graders.py (và scripts/gateway/bfcl_grader.py cho format=='bfcl').
  - Đáp án là no_call:
      * Model gọi tool -> 0.0.
      * Không gọi tool -> chấm theo bộ chấm no_call (10.0 nếu đạt, 0.0 nếu không đạt); score_source = "fallback_pass".
  - Đáp án có gọi tool nhưng tổng số cặp (lời gọi, tham số) trong đáp án == 0 (hàm 0 tham số):
      * Chấm theo bộ chấm chuẩn (10.0 nếu đạt, 0.0 nếu không đạt); score_source = "fallback_pass".
  - Đáp án có gọi tool với tổng số cặp (lời gọi, tham số) > 0:
      * Model không gọi tool / không parse được / sai tên hàm -> 0.0.
      * Còn lại: ghép 1-1 tối ưu các lời gọi cùng tên hàm (tối đa hóa tổng số cặp tham số khớp),
        so tham số theo đúng khớp mềm của graders.py (kể cả arg_aliases đã duyệt và _soft_words cho replay_steps)
        hoặc bfcl_grader.py (cho format=='bfcl').
      * score_0_10 = 10.0 * matched_pairs / total_gold_pairs; score_source = "arg_ratio".

Đầu ra:
  - data/gateway/v1/cell_scores/part_tool_call.jsonl
  - reports/router/irt_diem/part_tool_call.md
"""
from __future__ import annotations

import copy
import importlib.util
import json
import math
import re
import sys
from collections import Counter, defaultdict
from decimal import InvalidOperation
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

# Nạp scripts/gateway/bfcl_grader.py (bên trong đã nạp scripts/irt/graders.py thành 'irt_graders')
sys.path.insert(0, str(ROOT / "scripts" / "gateway"))
import bfcl_grader as B  # noqa: E402

G = B.G

# Quy tắc model từ scripts/router/v1/step1_2_irt.py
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

V1_DIR = ROOT / "data" / "gateway" / "v1"
OUT_JSONL = V1_DIR / "cell_scores" / "part_tool_call.jsonl"
OUT_REPORT = ROOT / "reports" / "router" / "irt_diem" / "part_tool_call.md"


def make_rec(r: dict[str, Any]) -> dict[str, Any]:
    """Chuyển bản ghi requests.jsonl sang dạng rec mà scripts/irt/graders.py nhận."""
    msgs = r["request"].get("messages") or []
    q = "\n".join(
        m.get("content", "")
        for m in msgs
        if m.get("role") == "user" and isinstance(m.get("content"), str)
    )
    return {
        "id": r["id"],
        "subtype": r["provenance"]["irt_subtype"],
        "tools": r["request"].get("tools") or [],
        "answer": r["eval"].get("answer"),
        "question": q,
    }


def max_weight_bipartite_match(weights: list[list[int]]) -> int:
    """Ghép 1-1 cực đại hóa tổng trọng số trên ma trận n_pred x n_gold (trọng số >= 0, -1 = cấm ghép).
    Dùng thuật toán Hungarian (Kuhn-Munkres) thuần Python (O(N^3)), chính xác tuyệt đối."""
    n_p = len(weights)
    if n_p == 0:
        return 0
    n_g = len(weights[0])
    if n_g == 0:
        return 0

    # Đệm thành ma trận vuông N x N với trọng số 0 cho các cạnh giả (không ghép)
    n = max(n_p, n_g)
    max_w = 0
    for row in weights:
        for v in row:
            if v > max_w:
                max_w = v
    if max_w <= 0:
        return 0

    # Biến thành bài toán cực tiểu hóa chi phí: cost = max_w - w (với cạnh cấm: w = 0 để không góp điểm)
    cost = [[max_w] * n for _ in range(n)]
    for i in range(n_p):
        for j in range(n_g):
            w = weights[i][j]
            if w > 0:
                cost[i][j] = max_w - w

    # Thuật toán Hungarian chuẩn (1-indexed)
    u = [0] * (n + 1)
    v = [0] * (n + 1)
    p = [0] * (n + 1)
    way = [0] * (n + 1)

    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        minv = [10**18] * (n + 1)
        used = [False] * (n + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = 10**18
            j1 = 0
            for j in range(1, n + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    total = 0
    for j in range(1, n + 1):
        i = p[j]
        if 1 <= i <= n_p and 1 <= j <= n_g and weights[i - 1][j - 1] > 0:
            total += weights[i - 1][j - 1]
    return total


# ------------------------------------------------------------------ Canonical hóa tham số (graders.py)
def _canonicalize_call_args_lenient(
    call: dict[str, Any],
    defs: dict[str, dict[str, Any]],
    labels: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Giống graders._canonical_single_args / canonical_calls nhưng KHÔNG ném lỗi khi thiếu
    tham số bắt buộc hoặc có tham số lạ, để tính được số cặp tham số khớp từng phần."""
    if not isinstance(call, dict):
        return None
    name = call.get("name")
    if not isinstance(name, str) or name not in defs:
        return None
    raw_args = call.get("arguments", {})
    if not isinstance(raw_args, dict):
        return None
    p = defs[name].get("parameters") or {}
    props = p.get("properties", p)
    if not isinstance(props, dict):
        props = {}
    args = dict(raw_args)
    req_set = set(p.get("required") or [])
    for k, v in props.items():
        if isinstance(v, dict) and "default" in v and k not in req_set:
            args.setdefault(k, v["default"])

    def expand(val_x: Any, desc: str | None = None) -> Any:
        if isinstance(val_x, str):
            if labels is not None:
                m = re.fullmatch(r"(\$var_\d+)\.([^$]+)\$", val_x)
                if m and m[1] in labels:
                    ref_call = labels[m[1]]
                    ref_res = _canonicalize_call_args_lenient(ref_call, defs, None)
                    if ref_res is not None:
                        return ("ref", (ref_res[0], tuple(sorted(ref_res[3].items()))), m[2])
            if desc:
                val_x = G._strip_schema_unit(val_x, desc)
        if isinstance(val_x, dict):
            return ("dict", tuple(sorted((kk, expand(xx)) for kk, xx in val_x.items())))
        if isinstance(val_x, list):
            return ("list", tuple(expand(xx) for xx in val_x))
        return G.val(val_x)

    canon: dict[str, Any] = {}
    for k, v in args.items():
        desc = props[k].get("description") if isinstance(props.get(k), dict) else None
        try:
            canon[k] = expand(v, desc)
        except (ValueError, TypeError, InvalidOperation):
            canon[k] = ("raw_err", repr(v))
    return name, props, args, canon


def _count_matched_args_std(
    pred_info: tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]],
    gold_info: tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]],
    soft_text: bool = False,
    wq: set[str] | None = None,
) -> int:
    pn, props, p_raw, p_can = pred_info
    gn, _, g_raw, g_can = gold_info
    if pn != gn:
        return -1
    matched = 0
    for k, gv in g_can.items():
        if k not in p_can:
            continue
        if p_can[k] == gv:
            matched += 1
            continue
        if (
            soft_text
            and isinstance(p_raw.get(k), str)
            and isinstance(g_raw.get(k), str)
            and G._is_free_text(g_raw[k], props.get(k))
        ):
            wp = G._soft_words(p_raw[k])
            wg = G._soft_words(g_raw[k])
            core = G._soft_words(g_raw[k].split(",", 1)[0]) or wg
            if core and wp and core <= wp and (wp - wg) <= (wq or set()):
                matched += 1
    return matched


# ------------------------------------------------------------------ Chấm điểm BFCL
def _count_matched_args_bfcl(
    pred: dict[str, Any],
    gold_name: str,
    gold_args: dict[str, Any],
    defs: dict[str, dict[str, Any]],
) -> int:
    """Số cặp (tham số) khớp theo đúng luật của bfcl_grader._call_ok."""
    if pred.get("name") != gold_name or gold_name not in defs:
        return -1
    params = defs[gold_name].get("parameters") or {}
    props = params.get("properties") or {}
    req_set = set(params.get("required") or [])
    args = pred.get("arguments") or {}
    if not isinstance(args, dict):
        return 0
    matched = 0
    for k, alts in gold_args.items():
        alts_list = alts if isinstance(alts, list) else [alts]
        if k not in args:
            if "" in alts_list and k not in req_set:
                matched += 1
            continue
        v = args[k]
        if v is None and None in alts_list:
            matched += 1
            continue
        if (
            isinstance(v, str)
            and any(isinstance(x, str) and x != "" and B.std(x) == B.std(v) for x in alts_list)
            and not B._type_ok(v, props.get(k))
        ):
            matched += 1
            continue
        if not B._type_ok(v, props.get(k)):
            continue
        if any(B._match(v, x, props.get(k)) for x in alts_list if x != ""):
            matched += 1
    return matched


def score_bfcl_cell(response: Any, r: dict[str, Any]) -> tuple[float, str]:
    meta = r["eval"].get("grading_metadata") or {}
    defs = {t["function"]["name"]: t["function"] for t in r["request"].get("tools") or []}

    if meta.get("decision_type") == "no_call" or r["provenance"]["irt_subtype"] == "no_call":
        passed = B.grade_bfcl(response, r)
        return (10.0 if passed else 0.0), "fallback_pass"

    golds = [(n, a) for c in meta.get("calls") or [] for n, a in c.items()]
    total_pairs = sum(len(a) for _, a in golds)
    if total_pairs == 0:
        passed = B.grade_bfcl(response, r)
        return (10.0 if passed else 0.0), "fallback_pass"

    try:
        preds, _ = B.extract_calls(response)
    except (ValueError, TypeError, KeyError):
        return 0.0, "arg_ratio"
    if not preds:
        return 0.0, "arg_ratio"

    weights = [
        [_count_matched_args_bfcl(p, gn, ga, defs) for gn, ga in golds]
        for p in preds
    ]
    matched = max_weight_bipartite_match(weights)
    return (10.0 * matched / total_pairs), "arg_ratio"


# ------------------------------------------------------------------ Chấm điểm replay_steps (complexfunc)
def _extract_replay_calls(response: Any, meta: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Trích toàn bộ lời gọi theo đúng cách grade_native_tool / grade_tool trích cho replay_steps."""
    nat = G.as_native(response)
    if nat is not None:
        steps = nat.get("steps")
        if isinstance(steps, list):
            flat: list[dict[str, Any]] = []
            for b in steps:
                try:
                    flat.extend(G.parse_calls(b))
                except (ValueError, TypeError, KeyError):
                    continue
            return flat or None
        try:
            calls = G.parse_calls(nat.get("tool_calls") or [])
            return calls or None
        except (ValueError, TypeError, KeyError):
            return None

    try:
        pred = G.obj(response)
    except (ValueError, TypeError):
        return None
    if isinstance(pred, dict):
        if "steps" in pred:
            pred = pred.get("steps")
        elif "tool_calls" in pred:
            pred = pred.get("tool_calls")
    if not isinstance(pred, list) or not pred:
        return None

    # Danh sách phẳng các lời gọi
    if isinstance(pred[0], dict) and ("name" in pred[0] or "function" in pred[0]):
        try:
            return G.parse_calls(pred) or None
        except (ValueError, TypeError, KeyError):
            return None

    # Danh sách các batch (steps)
    flat = []
    for b in pred:
        try:
            flat.extend(G.parse_calls(b))
        except (ValueError, TypeError, KeyError):
            continue
    return flat or None


def score_replay_cell(response: Any, rec: dict[str, Any], meta: dict[str, Any]) -> tuple[float, str]:
    defs = {G._fn(t)["name"]: G._fn(t) for t in rec.get("tools") or []}
    variants = G._replay_variants(meta)
    # Tổng số cặp (lời gọi, tham số) trong đáp án (sau khi bổ sung default giống _canonical_single_args)
    gold_infos_variants: list[list[tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]]] = []
    for v_steps in variants:
        flat_gold = [c for step in v_steps for c in step]
        infos = []
        for gc in flat_gold:
            info = _canonicalize_call_args_lenient(gc, defs)
            if info is not None:
                infos.append(info)
        gold_infos_variants.append(infos)

    total_pairs = sum(len(info[3]) for info in gold_infos_variants[0]) if gold_infos_variants else 0
    if total_pairs == 0:
        passed = G.grade_tool(response, rec, meta)
        return (10.0 if passed else 0.0), "fallback_pass"

    pred_calls = _extract_replay_calls(response, meta)
    if not pred_calls:
        return 0.0, "arg_ratio"

    pred_infos = [
        info for pc in pred_calls if (info := _canonicalize_call_args_lenient(pc, defs)) is not None
    ]
    if not pred_infos:
        return 0.0, "arg_ratio"

    q = rec.get("question") or ""
    wq = G._soft_words(q) if q else set()

    best_score = 0.0
    for gold_infos in gold_infos_variants:
        denom = sum(len(info[3]) for info in gold_infos)
        if denom == 0:
            continue
        weights = [
            [_count_matched_args_std(pi, gi, soft_text=True, wq=wq) for gi in gold_infos]
            for pi in pred_infos
        ]
        matched = max_weight_bipartite_match(weights)
        sc = 10.0 * matched / denom
        if sc > best_score:
            best_score = sc
    return best_score, "arg_ratio"


# ------------------------------------------------------------------ Chấm điểm chuẩn (graders.py)
def _extract_std_calls(response: Any) -> list[dict[str, Any]] | None:
    nat = G.as_native(response)
    if nat is not None:
        try:
            calls = G.parse_calls(nat.get("tool_calls") or [])
            return calls or None
        except (ValueError, TypeError, KeyError):
            return None
    try:
        calls = G.parse_calls(response)
        return calls or None
    except (ValueError, TypeError, KeyError):
        return None


def score_std_cell(response: Any, rec: dict[str, Any], meta: dict[str, Any]) -> tuple[float, str]:
    if rec["subtype"] == "no_call":
        passed = G.grade_tool(response, rec, meta)
        return (10.0 if passed else 0.0), "fallback_pass"

    defs = {G._fn(t)["name"]: G._fn(t) for t in rec.get("tools") or []}
    gold_base = meta["calls"] if "calls" in meta else G.parse_calls(rec["answer"])
    variants = G._tool_alias_variants(gold_base, meta)

    gold_infos_variants: list[list[tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]]] = []
    for gv in variants:
        g_labels = {c.get("label"): c for c in gv if c.get("label")}
        infos = []
        for gc in gv:
            info = _canonicalize_call_args_lenient(gc, defs, g_labels)
            if info is not None:
                infos.append(info)
        gold_infos_variants.append(infos)

    total_pairs = sum(len(info[3]) for info in gold_infos_variants[0]) if gold_infos_variants else 0
    if total_pairs == 0:
        passed = G.grade_tool(response, rec, meta)
        return (10.0 if passed else 0.0), "fallback_pass"

    pred_calls = _extract_std_calls(response)
    if not pred_calls:
        return 0.0, "arg_ratio"

    p_labels = {c.get("label"): c for c in pred_calls if c.get("label")}
    pred_infos = [
        info
        for pc in pred_calls
        if (info := _canonicalize_call_args_lenient(pc, defs, p_labels)) is not None
    ]
    if not pred_infos:
        return 0.0, "arg_ratio"

    best_score = 0.0
    for gold_infos in gold_infos_variants:
        denom = sum(len(info[3]) for info in gold_infos)
        if denom == 0:
            continue
        weights = [
            [_count_matched_args_std(pi, gi, soft_text=False) for gi in gold_infos]
            for pi in pred_infos
        ]
        matched = max_weight_bipartite_match(weights)
        sc = 10.0 * matched / denom
        if sc > best_score:
            best_score = sc
    return best_score, "arg_ratio"


def score_cell(response: Any, r: dict[str, Any]) -> tuple[float, str]:
    meta = r["eval"].get("grading_metadata") or {}
    if meta.get("format") == "bfcl":
        return score_bfcl_cell(response, r)
    rec = make_rec(r)
    if meta.get("replay_steps"):
        return score_replay_cell(response, rec, meta)
    return score_std_cell(response, rec, meta)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    req_path = V1_DIR / "requests.jsonl"
    mat_path = V1_DIR / "matrix.jsonl"

    reqs = [json.loads(l) for l in req_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    raw_cells = [json.loads(l) for l in mat_path.read_text(encoding="utf-8").splitlines() if l.strip()]

    req_by_id = {r["id"]: r for r in reqs}
    assert len(req_by_id) == len(reqs), "Trùng id trong requests.jsonl!"

    # Quy tắc chọn ô giống scripts/router/v1/step1_2_irt.py
    seen_keys: set[tuple[str, str]] = set()
    selected_cells: list[dict[str, Any]] = []
    for c in raw_cells:
        key = (c["item_id"], c["model"])
        assert key not in seen_keys, f"Trùng ô {key} trong matrix.jsonl!"
        seen_keys.add(key)
        assert c["item_id"] in req_by_id, f"Ô không có câu hỏi: {key}"
        assert isinstance(c.get("pass"), bool), f"Trường pass không phải bool tại {key}"
        if c["model"] not in FIT_MODEL_SET:
            continue
        if c.get("error") == "excluded_single_turn":
            continue
        r = req_by_id[c["item_id"]]
        if r["eval"].get("grading") != "tool_call":
            continue
        selected_cells.append(c)

    # Sắp thứ tự cố định (item_id, model)
    selected_cells.sort(key=lambda c: (c["item_id"], c["model"]))

    out_rows: list[dict[str, Any]] = []
    pass_true_lt10: list[dict[str, Any]] = []
    pass_false_eq10: list[dict[str, Any]] = []
    by_model: dict[str, list[float]] = defaultdict(list)
    by_source_kind: Counter = Counter()
    by_split: Counter = Counter()

    for c in selected_cells:
        r = req_by_id[c["item_id"]]
        score, src_kind = score_cell(c.get("response"), r)
        score = round(float(score), 6)
        row = {
            "item_id": c["item_id"],
            "model": c["model"],
            "run": c["run"],
            "split": r["split"],
            "grading": "tool_call",
            "score_0_10": score,
            "score_source": src_kind,
        }
        out_rows.append(row)
        by_model[c["model"]].append(score)
        by_source_kind[src_kind] += 1
        by_split[r["split"]] += 1

        if c["pass"] is True and not math.isclose(score, 10.0, abs_tol=1e-5):
            pass_true_lt10.append({
                "item_id": c["item_id"],
                "model": c["model"],
                "split": r["split"],
                "source": r["provenance"].get("source"),
                "subtype": r["provenance"].get("irt_subtype"),
                "score_0_10": score,
                "score_source": src_kind,
                "regrade": c.get("regrade"),
            })
        elif c["pass"] is False and math.isclose(score, 10.0, abs_tol=1e-5):
            pass_false_eq10.append({
                "item_id": c["item_id"],
                "model": c["model"],
                "split": r["split"],
                "source": r["provenance"].get("source"),
                "subtype": r["provenance"].get("irt_subtype"),
                "score_0_10": score,
                "score_source": src_kind,
                "regrade": c.get("regrade"),
            })

    # Ghi JSONL
    OUT_JSONL.parent.mkdir(parents=True, exist_ok=True)
    with OUT_JSONL.open("w", encoding="utf-8", newline="\n") as f:
        for row in out_rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    # In tóm tắt
    print(f"Đã ghi {len(out_rows)} ô vào {OUT_JSONL}")
    print(f"Split: {dict(by_split)} | score_source: {dict(by_source_kind)}")
    print(f"Ô pass=True nhưng score < 10: {len(pass_true_lt10)}")
    print(f"  Theo regrade: {Counter(x['regrade'] for x in pass_true_lt10)}")
    print(f"Ô pass=False nhưng score == 10: {len(pass_false_eq10)}")
    for x in pass_false_eq10[:20]:
        print("  pass=False & score=10:", x)

    # Ghi báo cáo ngắn
    OUT_REPORT.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    lines.append("# Điểm 0–10 cho nhóm `tool_call`\n")
    lines.append(f"- **Nguồn dữ liệu**: `data/gateway/v1/requests.jsonl` và `data/gateway/v1/matrix.jsonl` (quy tắc chọn ô giống `scripts/router/v1/step1_2_irt.py`: 12 model `FIT_MODELS`, `run=1`, không điền ô ảo).")
    lines.append(f"- **Đầu ra**: `data/gateway/v1/cell_scores/part_tool_call.jsonl`.")
    lines.append(f"- **Tổng số ô**: **{len(out_rows)}** (`train`: {by_split['train']}, `test`: {by_split['test']}).")
    lines.append(f"- **Theo `score_source`**: `arg_ratio` = {by_source_kind['arg_ratio']}, `fallback_pass` = {by_source_kind['fallback_pass']}.\n")

    lines.append("## Phân bố điểm theo model\n")
    lines.append("| Model | Số ô | Điểm TB | = 0 | (0, 5) | [5, 10) | = 10 |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for m in FIT_MODELS:
        sc = by_model.get(m, [])
        n = len(sc)
        mean_sc = sum(sc) / n if n else 0.0
        n_zero = sum(1 for x in sc if x == 0.0)
        n_low = sum(1 for x in sc if 0.0 < x < 5.0)
        n_mid = sum(1 for x in sc if 5.0 <= x < 10.0)
        n_ten = sum(1 for x in sc if math.isclose(x, 10.0, abs_tol=1e-5))
        lines.append(f"| `{m}` | {n} | {mean_sc:.3f} | {n_zero} | {n_low} | {n_mid} | {n_ten} |")
    lines.append("")

    lines.append("## Kiểm tra lệch với `pass`\n")
    regrade_cnt = Counter(x["regrade"] for x in pass_true_lt10)
    lines.append(f"- **Ô `pass=True` nhưng `score_0_10 < 10`**: **{len(pass_true_lt10)}** ô (theo trường `regrade`: {dict(regrade_cnt)}). Giữ nguyên điểm tính theo quy tắc, không tự sửa.")
    lines.append(f"- **Ô `pass=False` nhưng `score_0_10 == 10`**: **{len(pass_false_eq10)}** ô.\n")

    if pass_true_lt10:
        lines.append("### Danh sách ô `pass=True` nhưng `score_0_10 < 10`\n")
        lines.append("| item_id | model | split | source | subtype | score_0_10 | score_source | regrade |")
        lines.append("|---|---|---|---|---|---:|---|---|")
        for x in pass_true_lt10:
            lines.append(
                f"| `{x['item_id']}` | `{x['model']}` | {x['split']} | {x['source']} | {x['subtype']} | "
                f"{x['score_0_10']:.4f} | `{x['score_source']}` | `{x['regrade']}` |"
            )
        lines.append("")

    if pass_false_eq10:
        lines.append("### Danh sách ô `pass=False` nhưng `score_0_10 == 10`\n")
        lines.append("| item_id | model | split | source | subtype | score_0_10 | score_source | regrade |")
        lines.append("|---|---|---|---|---|---:|---|---|")
        for x in pass_false_eq10:
            lines.append(
                f"| `{x['item_id']}` | `{x['model']}` | {x['split']} | {x['source']} | {x['subtype']} | "
                f"{x['score_0_10']:.4f} | `{x['score_source']}` | `{x['regrade']}` |"
            )
        lines.append("")

    OUT_REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"Đã ghi báo cáo vào {OUT_REPORT}")


if __name__ == "__main__":
    main()
