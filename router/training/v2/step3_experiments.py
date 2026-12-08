"""Bước 3 v2: Huấn luyện và đánh giá 5-fold OOF cho 4 cấu hình đặc trưng (C0, C1, C2, C3) trên
7.120 bản ghi train (3.560 bản gốc + 3.560 bản viết lại).

Quy tắc:
  - Embedding gốc đọc trực tiếp từ data/router/v1/emb/A2_e5_small.npy (chỉ lấy 3.560 dòng split=train);
    embedding bản viết lại đọc từ data/router/v2/emb/A2_e5_small_rewritten.npy (kèm file .ids.json).
  - Cùng 5 fold folds_x.json (seed=42), bản viết lại LUÔN nằm cùng fold với bản gốc (cả outer lẫn inner).
  - Cùng LightGBM PCA-64 + isotonic, nhãn b/a từ GRM 3 bậc (data/router/v2/irt_grm_params.json & irt_folds/).
  - 4 cấu hình:
      * C0: đủ 52 đặc trưng như v1_retrain (31 v1 + 21 c4_*), xóa ngẫu nhiên 20% metadata c4_* khi train.
      * C1: như C0 nhưng bỏ 7 đặc trưng hình thức (n_lines, n_paragraphs, first_para_chars,
            longest_block_chars, has_choices, n_choices, choices_chars) và mọi c3_* (45 đặc trưng).
      * C2: như C1 và bỏ hẳn mọi c4_* metadata domain/use_case (24 đặc trưng).
      * C3: chỉ embedding PCA-64 + đặc trưng tools (n_tools, tools_json_chars, n_tool_params_total,
            n_tool_params_max, n_tool_required_params_total, c1_*) + log_n_tokens (13 đặc trưng).
  - Luật chọn: log-loss nhóm OOF thấp nhất trên BẢN VIẾT LẠI; nếu chênh < 0,01 so với mức thấp nhất
    thì chọn cấu hình ít đặc trưng hơn. Tuyệt đối KHÔNG dùng eval_natural hay 305 câu test.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V1_SCRIPTS = ROOT / "scripts" / "router" / "v1"
sys.path.insert(0, str(V1_SCRIPTS))
sys.path.insert(0, str(HERE))

import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

import torch  # noqa: E402

env_guard.enforce_torch_single_thread()
torch.set_default_dtype(torch.float32)

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import scipy.special  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts" / "router"))
import evaluate as EVAL_MOD  # noqa: E402
import irt_fit  # noqa: E402

from request_utils import (  # noqa: E402
    C1_COLS,
    C2_COLS,
    C3_COLS,
    C4_COLS,
    V1_31_COLS,
    transform_feature_matrix,
)

V1_GATEWAY_DIR = ROOT / "data" / "gateway" / "v1"
V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
DATA_DIR = ROOT / "data" / "router" / "v2"
EMB_DIR = DATA_DIR / "emb"
OOF_DIR = DATA_DIR / "oof"
IRT_FOLDS_DIR = DATA_DIR / "irt_folds"

GROUPS = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]
MODELS_12 = [
    "chat-claude-haiku-5-5",
    "chat-claude-opus-5-5",
    "chat-claude-sonnet-5-5",
    "chat-gemini-4-carbon",
    "chat-gemini-4-hydrogen",
    "chat-gemini-4-neon",
    "chat-gpt-6.2-astra",
    "chat-gpt-6.2-sol",
    "deepseek-v4-flash",
    "gemini-3.1-flash-lite",
    "gpt-5.6-luna",
    "qwen-flash",
]
TAUS_SWEEP = [round(float(x), 2) for x in np.arange(0.50, 0.995, 0.01)]

FORM_COLS_7 = {
    "n_lines",
    "n_paragraphs",
    "first_para_chars",
    "longest_block_chars",
    "has_choices",
    "n_choices",
    "choices_chars",
}
TOOL_V1_COLS_5 = [
    "n_tools",
    "tools_json_chars",
    "n_tool_params_total",
    "n_tool_params_max",
    "n_tool_required_params_total",
]

V2_CANDIDATE_SPECS: dict[str, dict[str, Any]] = {
    "C0": {
        "key": "C0",
        "name": "C0_full52_drop20",
        "description": "C0: Đủ 52 đặc trưng như v1_retrain (31 v1 + 21 c4_*), xóa ngẫu nhiên 20% metadata c4_* khi train",
        "feature_cols": list(V1_31_COLS) + list(C4_COLS),
        "feat_groups": ["C4"],
        "c4_train_drop_prob": 0.20,
    },
    "C1": {
        "key": "C1",
        "name": "C1_no_form45_drop20",
        "description": (
            "C1: Như C0 nhưng bỏ 7 đặc trưng hình thức (n_lines, n_paragraphs, first_para_chars, "
            "longest_block_chars, has_choices, n_choices, choices_chars) và mọi c3_* (45 đặc trưng), xóa 20% c4_*"
        ),
        "feature_cols": [c for c in V1_31_COLS if c not in FORM_COLS_7] + list(C4_COLS),
        "feat_groups": ["C4"],
        "c4_train_drop_prob": 0.20,
    },
    "C2": {
        "key": "C2",
        "name": "C2_no_form_no_meta24",
        "description": "C2: Như C1 và bỏ hẳn mọi c4_* metadata use_case/domain (24 đặc trưng)",
        "feature_cols": [c for c in V1_31_COLS if c not in FORM_COLS_7],
        "feat_groups": [],
        "c4_train_drop_prob": 0.0,
    },
    "C3": {
        "key": "C3",
        "name": "C3_emb_tools_tok13",
        "description": (
            "C3: Chỉ embedding PCA-64 + đặc trưng về tools (n_tools, tools_json_chars, n_tool_params_*, c1_*) "
            "+ log_n_tokens (13 đặc trưng)"
        ),
        "feature_cols": ["log_n_tokens"] + list(TOOL_V1_COLS_5) + list(C1_COLS),
        "feat_groups": ["C1"],
        "c4_train_drop_prob": 0.0,
    },
}

_STATE_CACHE: dict[str, Any] = {}


def get_train_context() -> dict[str, Any]:
    if "ctx" in _STATE_CACHE:
        return _STATE_CACHE["ctx"]

    base_ids: list[str] = json.loads((DATA_DIR / "base_train_ids.json").read_text(encoding="utf-8"))
    all_ids: list[str] = json.loads((DATA_DIR / "ids.json").read_text(encoding="utf-8"))
    N_base = len(base_ids)
    N_all = len(all_ids)
    assert N_base == 3560 and N_all == 7120
    assert all_ids[:N_base] == base_ids
    assert all_ids[N_base:] == [f"{it}__rew" for it in base_ids]

    folds_base_dict: dict[str, int] = json.loads((DATA_DIR / "folds_base.json").read_text(encoding="utf-8"))
    folds_all_dict: dict[str, int] = json.loads((DATA_DIR / "folds.json").read_text(encoding="utf-8"))
    fold_base_arr = np.array([int(folds_base_dict[it]) for it in base_ids], dtype=np.int64)
    fold_arr = np.array([int(folds_all_dict[it]) for it in all_ids], dtype=np.int64)
    assert np.array_equal(fold_arr[:N_base], fold_base_arr)
    assert np.array_equal(fold_arr[N_base:], fold_base_arr)

    req_by_id: dict[str, dict[str, Any]] = {}
    for line in (V1_GATEWAY_DIR / "requests.jsonl").open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["split"] != "train":
            continue
        req_by_id[r["id"]] = r
    assert len(req_by_id) == N_base

    group_to_idx = {g: j for j, g in enumerate(GROUPS)}
    model_to_idx = {m: j for j, m in enumerate(MODELS_12)}

    y_group_base = np.array([group_to_idx[req_by_id[it]["provenance"]["irt_operation"]] for it in base_ids], dtype=np.int64)
    group_ids_base = np.array([str(req_by_id[it]["provenance"]["group_id"]) for it in base_ids], dtype=object)
    y_group_idx = np.concatenate([y_group_base, y_group_base])
    group_ids = np.concatenate([group_ids_base, group_ids_base])
    base_idx_of_row = np.concatenate([np.arange(N_base, dtype=np.int64), np.arange(N_base, dtype=np.int64)])

    v1_all_ids = json.loads((V1_ROUTER_DIR / "ids.json").read_text(encoding="utf-8"))
    v1_pos = {it: idx for idx, it in enumerate(v1_all_ids)}
    train_row_in_v1 = np.array([v1_pos[it] for it in base_ids], dtype=np.int64)

    ccl = np.load(V1_ROUTER_DIR / "cell_cost_latency.npz", allow_pickle=False)
    ccl_models = [str(x) for x in ccl["models"].tolist()]
    col_map = np.array([ccl_models.index(m) for m in MODELS_12], dtype=np.int64)

    Y_mat_base = ccl["pass_mat"][train_row_in_v1][:, col_map].astype(np.float64)
    real_mask_base = ccl["has_real_cell"][train_row_in_v1][:, col_map].astype(bool)
    cost_mat_base = ccl["cost_usd_mat"][train_row_in_v1][:, col_map].astype(np.float64)
    complete_12_mask_base = np.all(real_mask_base, axis=1)
    assert int(complete_12_mask_base.sum()) == 1987

    Y_mat_all = np.vstack([Y_mat_base, Y_mat_base])
    real_mask_all = np.vstack([real_mask_base, real_mask_base])

    cost_table = json.loads((V1_ROUTER_DIR / "cost_latency_table.json").read_text(encoding="utf-8"))
    order_cheap = list(cost_table["order_cheap_to_expensive_12"])

    irt_folds: dict[int, dict[str, Any]] = {}
    theta_by_fold: dict[int, np.ndarray] = {}
    theta_oof_base = np.full((N_base, len(MODELS_12), len(GROUPS)), np.nan, dtype=np.float64)
    for k in range(5):
        fobj = json.loads((IRT_FOLDS_DIR / f"fold_{k}.json").read_text(encoding="utf-8"))
        assert fobj.get("model_type") == "grm_shared_grading_thresholds"
        irt_folds[k] = fobj
        th_mat = np.empty((len(MODELS_12), len(GROUPS)), dtype=np.float64)
        for mj, m in enumerate(MODELS_12):
            for gj, g in enumerate(GROUPS):
                th_mat[mj, gj] = float(fobj["theta"][m][g])
        theta_by_fold[k] = th_mat
        theta_oof_base[fold_base_arr == k] = th_mat
    theta_oof_all = np.concatenate([theta_oof_base, theta_oof_base], axis=0)

    grm_full = json.loads((DATA_DIR / "irt_grm_params.json").read_text(encoding="utf-8"))
    true_b_base = np.array([float(grm_full["items"][it]["b"]) for it in base_ids], dtype=np.float64)
    true_a_base = np.array([float(grm_full["items"][it]["a"]) for it in base_ids], dtype=np.float64)
    true_la_base = np.log(np.maximum(true_a_base, 1e-12))

    df_feat = pd.read_parquet(DATA_DIR / "features_v2.parquet").set_index("id").loc[all_ids]

    rng_boot = np.random.default_rng(42)
    boot_indices_base = rng_boot.integers(0, N_base, size=(200, N_base), dtype=np.int64)

    ctx = {
        "base_ids": base_ids,
        "all_ids": all_ids,
        "N_base": N_base,
        "N_all": N_all,
        "train_row_in_v1": train_row_in_v1,
        "base_idx_of_row": base_idx_of_row,
        "fold_base_arr": fold_base_arr,
        "fold_arr": fold_arr,
        "y_group_base": y_group_base,
        "y_group_idx": y_group_idx,
        "group_ids_base": group_ids_base,
        "group_ids": group_ids,
        "Y_mat_base": Y_mat_base,
        "real_mask_base": real_mask_base,
        "Y_mat_all": Y_mat_all,
        "real_mask_all": real_mask_all,
        "complete_12_mask_base": complete_12_mask_base,
        "cost_mat_base": cost_mat_base,
        "order_cheap": order_cheap,
        "model_to_idx": model_to_idx,
        "irt_folds": irt_folds,
        "theta_by_fold": theta_by_fold,
        "theta_oof_base": theta_oof_base,
        "theta_oof_all": theta_oof_all,
        "true_b_base": true_b_base,
        "true_a_base": true_a_base,
        "true_la_base": true_la_base,
        "df_feat": df_feat,
        "boot_indices_base": boot_indices_base,
    }
    _STATE_CACHE["ctx"] = ctx
    return ctx


def load_train_emb(emb_cfg: str = "A2_e5_small") -> tuple[np.ndarray, dict[str, Any]]:
    """Nạp embedding bản gốc trực tiếp từ data/router/v1/emb/<emb_cfg>.npy (chỉ 3.560 dòng split=train)
    và embedding bản viết lại từ data/router/v2/emb/<emb_cfg>_rewritten.npy (kèm kiểm tra thứ tự id).
    """
    cache_key = f"emb::{emb_cfg}"
    if cache_key in _STATE_CACHE:
        return _STATE_CACHE[cache_key]

    ctx = get_train_context()
    base_ids = ctx["base_ids"]

    # 1. Bản gốc dùng lại từ v1
    v1_npy = V1_ROUTER_DIR / "emb" / f"{emb_cfg}.npy"
    v1_meta_p = V1_ROUTER_DIR / "emb" / f"{emb_cfg}.meta.json"
    if not v1_npy.exists():
        raise FileNotFoundError(f"Thiếu embedding bản gốc v1: {v1_npy}")
    v1_arr = np.load(v1_npy, mmap_mode="r")
    emb_orig = np.array(v1_arr[ctx["train_row_in_v1"]], dtype=np.float32, copy=True)
    del v1_arr

    # 2. Bản viết lại từ data/router/v2/emb/<emb_cfg>_rewritten.npy
    rew_npy = EMB_DIR / f"{emb_cfg}_rewritten.npy"
    rew_ids_p = EMB_DIR / f"{emb_cfg}_rewritten.ids.json"
    rew_meta_p = EMB_DIR / f"{emb_cfg}_rewritten.meta.json"
    if not rew_npy.exists() or not rew_ids_p.exists():
        raise FileNotFoundError(f"Chưa có {rew_npy} hoặc {rew_ids_p}")

    rew_ids = json.loads(rew_ids_p.read_text(encoding="utf-8"))
    rew_arr = np.load(rew_npy)
    assert len(rew_ids) == rew_arr.shape[0], f"Lệch số dòng rewritten ids ({len(rew_ids)}) vs npy ({rew_arr.shape})"
    if rew_ids == base_ids:
        emb_rew = rew_arr.astype(np.float32, copy=False)
    else:
        r_pos = {it: idx for idx, it in enumerate(rew_ids)}
        emb_rew = np.array(rew_arr[[r_pos[it] for it in base_ids]], dtype=np.float32, copy=True)

    assert emb_orig.shape == (3560, 384) and emb_rew.shape == (3560, 384)
    emb_all = np.vstack([emb_orig, emb_rew]).astype(np.float32, copy=False)

    meta = json.loads(rew_meta_p.read_text(encoding="utf-8")) if rew_meta_p.exists() else {}
    if not meta.get("bench_1thread") and v1_meta_p.exists():
        meta["bench_1thread"] = json.loads(v1_meta_p.read_text(encoding="utf-8")).get("bench_1thread", {})
    meta.setdefault("model_key", "e5_small")
    meta.setdefault("b_mode", "B1")
    meta.setdefault("max_length", 512)

    _STATE_CACHE[cache_key] = (emb_all, meta)
    return emb_all, meta


def make_inner_indices(fold_k: int, seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    ctx = get_train_context()
    N_base = ctx["N_base"]
    outer_tr_base = np.where(ctx["fold_base_arr"] != fold_k)[0]
    y_sub = ctx["y_group_base"][outer_tr_base]
    g_sub = ctx["group_ids_base"][outer_tr_base]
    sgkf = StratifiedGroupKFold(n_splits=10, shuffle=True, random_state=seed + int(fold_k))
    tr_rel, va_rel = next(sgkf.split(np.zeros(len(outer_tr_base)), y_sub, g_sub))
    in_tr_base = outer_tr_base[tr_rel]
    in_va_base = outer_tr_base[va_rel]

    in_tr = np.concatenate([in_tr_base, in_tr_base + N_base])
    in_va = np.concatenate([in_va_base, in_va_base + N_base])
    assert set(in_tr_base.tolist()).isdisjoint(set(in_va_base.tolist()))
    assert set(ctx["group_ids"][in_tr].tolist()).isdisjoint(set(ctx["group_ids"][in_va].tolist()))
    return in_tr, in_va


def blank_c4_metadata_matrix(
    f_mat: np.ndarray,
    col_names: list[str],
    drop_prob: float = 0.20,
    seed: int = 42,
) -> tuple[np.ndarray, int]:
    out = f_mat.copy()
    c4_idx = [i for i, c in enumerate(col_names) if c in C4_COLS]
    if not c4_idx or drop_prob <= 0.0:
        return out, 0
    if drop_prob >= 1.0:
        mask = np.ones(out.shape[0], dtype=bool)
    else:
        rng = np.random.default_rng(seed)
        mask = rng.random(out.shape[0]) < drop_prob
    if np.any(mask):
        for j in c4_idx:
            cname = col_names[j]
            out[mask, j] = 1.0 if cname in ("c4_dom_chung", "c4_uc_khong_ro") else 0.0
    return out, int(mask.sum())


def build_feature_matrices_from_cols(
    tr_idx: np.ndarray,
    va_idx: np.ndarray,
    feature_cols: list[str],
    train_c4_drop_prob: float = 0.0,
    train_drop_seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    ctx = get_train_context()
    df_feat = ctx["df_feat"]

    raw_tr = df_feat.iloc[tr_idx][feature_cols].to_numpy(dtype=np.float64)
    raw_va = df_feat.iloc[va_idx][feature_cols].to_numpy(dtype=np.float64)

    f_tr = transform_feature_matrix(raw_tr, feature_cols)
    f_va = transform_feature_matrix(raw_va, feature_cols)

    if train_c4_drop_prob > 0.0:
        f_tr, _ = blank_c4_metadata_matrix(f_tr, feature_cols, drop_prob=train_c4_drop_prob, seed=train_drop_seed)

    return f_tr, f_va


def p_from_irt_heads(pg: np.ndarray, b: np.ndarray, log_a: np.ndarray, theta_3d: np.ndarray) -> np.ndarray:
    a = np.exp(np.clip(log_a, -10.0, 10.0))
    z = a[:, None, None] * (theta_3d - b[:, None, None])
    sig = scipy.special.expit(z)
    pg_norm = pg / np.maximum(pg.sum(axis=1, keepdims=True), 1e-12)
    return np.einsum("ig,img->im", pg_norm, sig)


def calibrate_cross_fold(P_raw_all: np.ndarray, method: str = "isotonic") -> np.ndarray:
    ctx = get_train_context()
    fold_arr = ctx["fold_arr"]
    Y_mat_all = ctx["Y_mat_all"]
    real_mask_all = ctx["real_mask_all"]

    if method == "none":
        return P_raw_all.copy()
    if method != "isotonic":
        raise ValueError(f"v2 giữ nguyên cấu hình isotonic đã chọn, gặp {method}")

    P_cal = np.full_like(P_raw_all, np.nan, dtype=np.float64)
    for k in range(5):
        tr_r = (fold_arr != k) & (fold_arr >= 0)
        va_r = fold_arr == k
        m_tr = real_mask_all[tr_r]
        p_tr = np.clip(P_raw_all[tr_r][m_tr], 1e-6, 1.0 - 1e-6)
        y_tr = Y_mat_all[tr_r][m_tr].astype(np.int64)
        p_va = np.clip(P_raw_all[va_r], 1e-6, 1.0 - 1e-6)

        iso = IsotonicRegression(y_min=1e-4, y_max=1.0 - 1e-4, out_of_bounds="clip")
        iso.fit(p_tr, y_tr)
        P_cal[va_r] = iso.predict(p_va.ravel()).reshape(p_va.shape)
    return P_cal


def evaluate_oof_slice(
    P_slice: np.ndarray,
    pg_slice: np.ndarray,
    b_slice: np.ndarray,
    la_slice: np.ndarray,
    emb_meta: dict[str, Any],
    extra_head_ms: float = 1.20,
) -> dict[str, Any]:
    ctx = get_train_context()
    Y_mat = ctx["Y_mat_base"]
    real_mask = ctx["real_mask_base"] & ctx["complete_12_mask_base"][:, None]
    x_mask = ctx["complete_12_mask_base"]
    cost_mat = ctx["cost_mat_base"]
    y_grp = ctx["y_group_base"]
    boot_indices = ctx["boot_indices_base"]

    Q_clip = np.clip(np.nan_to_num(P_slice, nan=0.5), 1e-6, 1.0 - 1e-6)
    Y_zero = np.where(real_mask, Y_mat, 0.0)
    cell_nll = -(Y_zero * np.log(Q_clip) + (1.0 - Y_zero) * np.log(1.0 - Q_clip))
    cell_nll_real = np.where(real_mask, cell_nll, 0.0)
    item_nll_sum = cell_nll_real.sum(axis=1)
    item_n_real = real_mask.sum(axis=1).astype(np.float64)

    ll_point = float(item_nll_sum.sum() / item_n_real.sum())
    boot_draws = item_nll_sum[boot_indices].sum(axis=1) / item_n_real[boot_indices].sum(axis=1)
    ci_lo, ci_hi = float(np.percentile(boot_draws, 2.5)), float(np.percentile(boot_draws, 97.5))
    ll_se = float(np.std(boot_draws, ddof=1))

    y_flat = Y_mat[real_mask].astype(np.int64)
    q_flat = Q_clip[real_mask]
    auc_val = float(irt_fit.auc(y_flat, q_flat))

    edges = np.linspace(0.0, 1.0, 11)
    ece_val = 0.0
    n_tot = len(y_flat)
    for b_i in range(10):
        lo, hi = edges[b_i], edges[b_i + 1]
        msk = (q_flat >= lo) & (q_flat <= hi if b_i == 9 else q_flat < hi)
        cnt = int(msk.sum())
        if cnt > 0:
            ece_val += (cnt / n_tot) * abs(float(q_flat[msk].mean()) - float(y_flat[msk].mean()))

    pg_x = pg_slice[x_mask].astype(np.float64)
    pg_x = np.clip(pg_x, 1e-15, 1.0)
    pg_x = pg_x / pg_x.sum(axis=1, keepdims=True)
    yg_x = y_grp[x_mask]
    pred_g_x = np.argmax(pg_x, axis=1)

    grp_acc = float(np.mean(pred_g_x == yg_x))
    grp_ll = float(-np.mean(np.log(pg_x[np.arange(len(yg_x)), yg_x])))
    per_group_acc: dict[str, dict[str, Any]] = {}
    for gj, gname in enumerate(GROUPS):
        gm = yg_x == gj
        n_g = int(gm.sum())
        n_ok = int((pred_g_x[gm] == gj).sum())
        per_group_acc[gname] = {
            "n": n_g,
            "correct": n_ok,
            "acc": float(n_ok / max(n_g, 1)),
        }

    pred_b_x = b_slice[x_mask].astype(np.float64)
    pred_la_x = la_slice[x_mask].astype(np.float64)
    pred_a_x = np.exp(pred_la_x)

    true_b_x = ctx["true_b_base"][x_mask]
    true_a_x = ctx["true_a_base"][x_mask]
    true_la_x = ctx["true_la_base"][x_mask]

    b_mae = float(np.mean(np.abs(pred_b_x - true_b_x)))
    b_rmse = float(np.sqrt(np.mean((pred_b_x - true_b_x) ** 2)))
    a_mae = float(np.mean(np.abs(pred_a_x - true_a_x)))
    a_rmse = float(np.sqrt(np.mean((pred_a_x - true_a_x) ** 2)))
    la_mae = float(np.mean(np.abs(pred_la_x - true_la_x)))
    la_rmse = float(np.sqrt(np.mean((pred_la_x - true_la_x) ** 2)))

    order_cheap = ctx["order_cheap"]
    m2i = ctx["model_to_idx"]
    ord_cols = np.array([m2i[m] for m in order_cheap], dtype=np.int64)
    P_ord = P_slice[x_mask][:, ord_cols]
    Y_ord = Y_mat[x_mask][:, ord_cols]
    C_ord = cost_mat[x_mask][:, ord_cols]

    single_st = {
        m: {"acc": float(np.mean(Y_ord[:, col])), "cost": float(np.mean(C_ord[:, col]))}
        for col, m in enumerate(order_cheap)
    }
    cheap_m = min(order_cheap, key=lambda m: (single_st[m]["cost"], m))
    strong_m = max(order_cheap, key=lambda m: (single_st[m]["acc"], -single_st[m]["cost"]))
    c0, a0 = single_st[cheap_m]["cost"], single_st[cheap_m]["acc"]
    c1, a1 = single_st[strong_m]["cost"], single_st[strong_m]["acc"]

    fb_col = np.argmax(P_ord, axis=1)
    rows_idx = np.arange(len(P_ord))
    sweep_pts: list[tuple[float, float]] = []
    for tau in TAUS_SWEEP:
        ge = P_ord >= tau
        has = np.any(ge, axis=1)
        ch = np.where(has, np.argmax(ge, axis=1), fb_col)
        sweep_pts.append((float(np.mean(C_ord[rows_idx, ch])), float(np.mean(Y_ord[rows_idx, ch]))))
    apgr_real, _ = EVAL_MOD.apgr(sweep_pts, c0, c1, a0, a1)

    b1t = emb_meta.get("bench_1thread", {})
    p50_ms = round(float(b1t.get("p50_ms", 0.0)) + extra_head_ms, 2) if b1t else None
    p95_ms = round(float(b1t.get("p95_ms", 0.0)) + extra_head_ms, 2) if b1t else None
    ram_mb = round(float(b1t.get("ram_peak_mb", emb_meta.get("peak_ram_mb", 0.0))), 1) if (b1t or emb_meta) else None

    return {
        "n_eval_x_items": int(x_mask.sum()),
        "group_acc": grp_acc,
        "group_log_loss": grp_ll,
        "per_group_acc": per_group_acc,
        "b_mae": b_mae,
        "b_rmse": b_rmse,
        "a_mae": a_mae,
        "a_rmse": a_rmse,
        "log_a_mae": la_mae,
        "log_a_rmse": la_rmse,
        "log_loss": ll_point,
        "ll_se": ll_se,
        "ci95_lo": ci_lo,
        "ci95_hi": ci_hi,
        "boot_draws": boot_draws,
        "auc": auc_val,
        "ece": float(ece_val),
        "apgr_oof_real": float(apgr_real),
        "p50_ms": p50_ms,
        "p95_ms": p95_ms,
        "peak_ram_mb": ram_mb,
    }


def run_cv_candidate(
    spec_key: str,
    emb_cfg: str = "A2_e5_small",
    calibration: str = "isotonic",
    force: bool = False,
) -> dict[str, Any]:
    import lightgbm as lgb

    spec = V2_CANDIDATE_SPECS[spec_key]
    name = spec["name"]
    feature_cols: list[str] = list(spec["feature_cols"])
    feat_groups: list[str] = list(spec["feat_groups"])
    c4_drop_prob = float(spec["c4_train_drop_prob"])
    has_c4 = any(c in C4_COLS for c in feature_cols)

    OOF_DIR.mkdir(parents=True, exist_ok=True)
    npz_path = OOF_DIR / f"{name}.npz"
    json_path = OOF_DIR / f"{name}.json"

    if npz_path.exists() and json_path.exists() and not force:
        return json.loads(json_path.read_text(encoding="utf-8"))

    ctx = get_train_context()
    emb, emb_meta = load_train_emb(emb_cfg)

    t0 = time.perf_counter()
    N_base = ctx["N_base"]
    N_all = ctx["N_all"]
    base_ids = ctx["base_ids"]
    base_idx_of_row = ctx["base_idx_of_row"]
    fold_base_arr = ctx["fold_base_arr"]
    y_grp = ctx["y_group_idx"]

    oof_pg = np.full((N_all, 6), np.nan, dtype=np.float64)
    oof_b = np.full(N_all, np.nan, dtype=np.float64)
    oof_la = np.full(N_all, np.nan, dtype=np.float64)

    oof_pg_nometa = np.full((N_all, 6), np.nan, dtype=np.float64)
    oof_b_nometa = np.full(N_all, np.nan, dtype=np.float64)
    oof_la_nometa = np.full(N_all, np.nan, dtype=np.float64)

    chosen_hps: list[dict[str, Any]] = []
    print(f"\n--- [{spec_key}] {name} ({len(feature_cols)} đặc trưng, c4_drop={c4_drop_prob:.0%}) ---", flush=True)

    for k in range(5):
        tf0 = time.perf_counter()
        fk_items = ctx["irt_folds"][k]["items"]

        otr_base = np.where(fold_base_arr != k)[0]
        ova_base = np.where(fold_base_arr == k)[0]
        otr = np.concatenate([otr_base, otr_base + N_base])
        ova = np.concatenate([ova_base, ova_base + N_base])

        assert set(base_idx_of_row[otr].tolist()).isdisjoint(set(base_idx_of_row[ova].tolist()))
        assert set(ctx["group_ids"][otr].tolist()).isdisjoint(set(ctx["group_ids"][ova].tolist()))

        in_tr, in_va = make_inner_indices(k, seed=42)

        pca_in = PCA(n_components=64, random_state=42 + k)
        e_itr = pca_in.fit_transform(emb[in_tr])
        e_iva = pca_in.transform(emb[in_va])
        f_itr, f_iva = build_feature_matrices_from_cols(
            in_tr, in_va, feature_cols, train_c4_drop_prob=c4_drop_prob, train_drop_seed=4200 + k
        )
        x_itr = np.hstack([e_itr, f_itr]).astype(np.float32)
        x_iva = np.hstack([e_iva, f_iva]).astype(np.float32)

        b_itr = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["b"]) for i in in_tr], dtype=np.float64)
        b_iva = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["b"]) for i in in_va], dtype=np.float64)
        la_itr = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["log_a"]) for i in in_tr], dtype=np.float64)
        la_iva = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["log_a"]) for i in in_va], dtype=np.float64)

        clf_i = lgb.LGBMClassifier(
            objective="multiclass", num_class=6, n_estimators=400, learning_rate=0.05,
            num_leaves=31, min_child_samples=20, subsample=0.8, colsample_bytree=0.8,
            n_jobs=1, random_state=42 + k, verbose=-1,
        )
        clf_i.fit(x_itr, y_grp[in_tr], eval_set=[(x_iva, y_grp[in_va])], callbacks=[lgb.early_stopping(25, verbose=False)])
        n_est_g = max(int(clf_i.best_iteration_ or 80), 20)

        rb_i = lgb.LGBMRegressor(
            n_estimators=400, learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=142 + k, verbose=-1,
        )
        rb_i.fit(x_itr, b_itr, eval_set=[(x_iva, b_iva)], callbacks=[lgb.early_stopping(25, verbose=False)])
        n_est_b = max(int(rb_i.best_iteration_ or 80), 20)

        ra_i = lgb.LGBMRegressor(
            n_estimators=400, learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=242 + k, verbose=-1,
        )
        ra_i.fit(x_itr, la_itr, eval_set=[(x_iva, la_iva)], callbacks=[lgb.early_stopping(25, verbose=False)])
        n_est_a = max(int(ra_i.best_iteration_ or 60), 15)

        chosen_hps.append({"fold": k, "n_est_g": n_est_g, "n_est_b": n_est_b, "n_est_a": n_est_a})

        pca_out = PCA(n_components=64, random_state=42 + k)
        e_otr = pca_out.fit_transform(emb[otr])
        e_ova = pca_out.transform(emb[ova])
        f_otr, f_ova = build_feature_matrices_from_cols(
            otr, ova, feature_cols, train_c4_drop_prob=c4_drop_prob, train_drop_seed=4250 + k
        )
        x_otr = np.hstack([e_otr, f_otr]).astype(np.float32)
        x_ova = np.hstack([e_ova, f_ova]).astype(np.float32)

        b_otr = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["b"]) for i in otr], dtype=np.float64)
        la_otr = np.array([float(fk_items[base_ids[base_idx_of_row[i]]]["log_a"]) for i in otr], dtype=np.float64)

        clf_o = lgb.LGBMClassifier(
            objective="multiclass", num_class=6, n_estimators=n_est_g, learning_rate=0.05,
            num_leaves=31, min_child_samples=20, subsample=0.8, colsample_bytree=0.8,
            n_jobs=1, random_state=42 + k, verbose=-1,
        ).fit(x_otr, y_grp[otr])
        rb_o = lgb.LGBMRegressor(
            n_estimators=n_est_b, learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=142 + k, verbose=-1,
        ).fit(x_otr, b_otr)
        ra_o = lgb.LGBMRegressor(
            n_estimators=n_est_a, learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=242 + k, verbose=-1,
        ).fit(x_otr, la_otr)

        oof_pg[ova] = clf_o.predict_proba(x_ova)
        oof_b[ova] = rb_o.predict(x_ova)
        oof_la[ova] = np.clip(ra_o.predict(x_ova), -2.5, 2.5)

        if has_c4:
            f_ova_nometa, _ = blank_c4_metadata_matrix(f_ova, feature_cols, drop_prob=1.0, seed=0)
            x_ova_nometa = np.hstack([e_ova, f_ova_nometa]).astype(np.float32)
            oof_pg_nometa[ova] = clf_o.predict_proba(x_ova_nometa)
            oof_b_nometa[ova] = rb_o.predict(x_ova_nometa)
            oof_la_nometa[ova] = np.clip(ra_o.predict(x_ova_nometa), -2.5, 2.5)
        else:
            oof_pg_nometa[ova] = oof_pg[ova]
            oof_b_nometa[ova] = oof_b[ova]
            oof_la_nometa[ova] = oof_la[ova]

        print(
            f"  [{spec_key} fold {k}] trees=({n_est_g}, {n_est_b}, {n_est_a}) | {time.perf_counter()-tf0:.2f}s",
            flush=True,
        )

    oof_P_raw = p_from_irt_heads(oof_pg, oof_b, oof_la, ctx["theta_oof_all"])
    P_cal = calibrate_cross_fold(oof_P_raw, method=calibration)

    if has_c4:
        oof_P_raw_nometa = p_from_irt_heads(oof_pg_nometa, oof_b_nometa, oof_la_nometa, ctx["theta_oof_all"])
        P_cal_nometa = calibrate_cross_fold(oof_P_raw_nometa, method=calibration)
    else:
        oof_P_raw_nometa = oof_P_raw
        P_cal_nometa = P_cal

    ev_orig = evaluate_oof_slice(P_cal[:N_base], oof_pg[:N_base], oof_b[:N_base], oof_la[:N_base], emb_meta)
    ev_rew = evaluate_oof_slice(P_cal[N_base:], oof_pg[N_base:], oof_b[N_base:], oof_la[N_base:], emb_meta)
    ev_orig_nometa = evaluate_oof_slice(
        P_cal_nometa[:N_base], oof_pg_nometa[:N_base], oof_b_nometa[:N_base], oof_la_nometa[:N_base], emb_meta
    )
    ev_rew_nometa = evaluate_oof_slice(
        P_cal_nometa[N_base:], oof_pg_nometa[N_base:], oof_b_nometa[N_base:], oof_la_nometa[N_base:], emb_meta
    )

    train_s = round(time.perf_counter() - t0, 2)

    np.savez_compressed(
        npz_path,
        item_ids=np.asarray(ctx["all_ids"], dtype="U64"),
        base_ids=np.asarray(ctx["base_ids"], dtype="U64"),
        fold=ctx["fold_arr"],
        fold_base=ctx["fold_base_arr"],
        P=P_cal.astype(np.float32),
        P_raw=oof_P_raw.astype(np.float32),
        p_group=oof_pg.astype(np.float32),
        b=oof_b.astype(np.float32),
        log_a=oof_la.astype(np.float32),
        P_nometa=P_cal_nometa.astype(np.float32),
        P_raw_nometa=oof_P_raw_nometa.astype(np.float32),
        p_group_nometa=oof_pg_nometa.astype(np.float32),
        b_nometa=oof_b_nometa.astype(np.float32),
        log_a_nometa=oof_la_nometa.astype(np.float32),
        boot_draws_orig=ev_orig["boot_draws"].astype(np.float64),
        boot_draws_rew=ev_rew["boot_draws"].astype(np.float64),
    )

    def _strip_boot(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if k != "boot_draws"}

    record = {
        "spec_key": spec_key,
        "name": name,
        "version": "v2",
        "description": spec["description"],
        "emb_cfg": emb_cfg,
        "feature_cols": feature_cols,
        "n_features": len(feature_cols),
        "feat_groups": feat_groups,
        "head_type": "lightgbm_pca64",
        "calibration": calibration,
        "c4_train_drop_prob": c4_drop_prob,
        "n_train_base_items": N_base,
        "n_train_total_rows": N_all,
        "n_eval_x_items": 1987,
        "oof_orig": _strip_boot(ev_orig),
        "oof_rewritten": _strip_boot(ev_rew),
        "oof_orig_nometa": _strip_boot(ev_orig_nometa),
        "oof_rewritten_nometa": _strip_boot(ev_rew_nometa),
        "train_time_s": train_s,
        "chosen_hparams": chosen_hps,
    }
    json_path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"[{spec_key} OOF gốc]      GrpAcc={ev_orig['group_acc']*100:.2f}% | GrpLL={ev_orig['group_log_loss']:.4f} | "
        f"MAE(b)={ev_orig['b_mae']:.4f} | MAE(a)={ev_orig['a_mae']:.4f} | CellLL={ev_orig['log_loss']:.4f}",
        flush=True,
    )
    print(
        f"[{spec_key} OOF viết lại] GrpAcc={ev_rew['group_acc']*100:.2f}% | GrpLL={ev_rew['group_log_loss']:.4f} | "
        f"MAE(b)={ev_rew['b_mae']:.4f} | MAE(a)={ev_rew['a_mae']:.4f} | CellLL={ev_rew['log_loss']:.4f} | ({train_s:.1f}s)",
        flush=True,
    )
    return record


def select_best_v2_candidate(records: list[dict[str, Any]], tol: float = 0.01) -> tuple[dict[str, Any], str]:
    """Luật chọn: cấu hình có log-loss nhóm OOF thấp nhất trên BẢN VIẾT LẠI;
    nếu chênh dưới 0,01 so với mức thấp nhất thì chọn cấu hình ít đặc trưng hơn.
    """
    best_ll_rec = min(records, key=lambda r: (float(r["oof_rewritten"]["group_log_loss"]), int(r["n_features"])))
    min_grp_ll = float(best_ll_rec["oof_rewritten"]["group_log_loss"])

    within_tol = [
        r for r in records if (float(r["oof_rewritten"]["group_log_loss"]) - min_grp_ll) < tol
    ]
    chosen = min(within_tol, key=lambda r: (int(r["n_features"]), float(r["oof_rewritten"]["group_log_loss"])))

    cand_desc = ", ".join(
        f"{r['spec_key']} ({r['n_features']} đặc trưng, GrpLL viết lại = {r['oof_rewritten']['group_log_loss']:.4f}, "
        f"Δ = +{r['oof_rewritten']['group_log_loss'] - min_grp_ll:.4f})"
        for r in sorted(records, key=lambda x: x["spec_key"])
    )
    if chosen["spec_key"] == best_ll_rec["spec_key"]:
        reason = (
            f"Chọn {chosen['spec_key']} ({chosen['name']}, {chosen['n_features']} đặc trưng): đạt log-loss nhóm OOF "
            f"thấp nhất trên bản viết lại ({min_grp_ll:.4f}) và không có cấu hình nào ít đặc trưng hơn nằm trong ngưỡng "
            f"chênh < {tol:.2f}. Chi tiết 4 cấu hình: {cand_desc}."
        )
    else:
        diff = float(chosen["oof_rewritten"]["group_log_loss"]) - min_grp_ll
        reason = (
            f"Chọn {chosen['spec_key']} ({chosen['name']}, {chosen['n_features']} đặc trưng): cấu hình có log-loss nhóm OOF "
            f"thấp nhất trên bản viết lại là {best_ll_rec['spec_key']} ({best_ll_rec['n_features']} đặc trưng, {min_grp_ll:.4f}), "
            f"nhưng {chosen['spec_key']} chỉ chênh +{diff:.4f} < {tol:.2f} ({chosen['oof_rewritten']['group_log_loss']:.4f}) "
            f"và ít đặc trưng hơn ({chosen['n_features']} vs {best_ll_rec['n_features']}), đúng quy tắc chọn. "
            f"Chi tiết 4 cấu hình: {cand_desc}."
        )
    return chosen, reason


def run_all_4_candidates(force: bool = False) -> dict[str, Any]:
    t0 = time.perf_counter()
    records = [run_cv_candidate(k, force=force) for k in ("C0", "C1", "C2", "C3")]
    chosen, reason = select_best_v2_candidate(records, tol=0.01)

    summary = {
        "chosen_spec_key": chosen["spec_key"],
        "chosen_config": chosen["name"],
        "selection_rule": (
            "Log-loss nhóm OOF thấp nhất trên BẢN VIẾT LẠI (1.987 câu X); nếu chênh < 0,01 so với mức thấp nhất "
            "thì chọn cấu hình ít đặc trưng hơn. Không dùng eval_natural hay 305 câu test."
        ),
        "reason": reason,
        "total_4candidates_cv_time_s": round(time.perf_counter() - t0, 2),
        "candidates": {r["spec_key"]: r for r in records},
    }
    (DATA_DIR / "ablation_4configs.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    chosen_out = {
        "chosen_spec_key": chosen["spec_key"],
        "chosen_config": chosen["name"],
        "version": "v2",
        "selection_rule": summary["selection_rule"],
        "reason": reason,
        "oof_metrics_orig": chosen["oof_orig"],
        "oof_metrics_rewritten": chosen["oof_rewritten"],
        "spec": {
            "spec_key": chosen["spec_key"],
            "description": chosen["description"],
            "emb_cfg": chosen["emb_cfg"],
            "model_key": "e5_small",
            "b_mode": "B1",
            "max_length": 512,
            "backend": "torch",
            "feature_cols": chosen["feature_cols"],
            "n_features": chosen["n_features"],
            "feat_groups": chosen["feat_groups"],
            "c4_train_drop_prob": chosen["c4_train_drop_prob"],
            "head_type": "lightgbm_pca64",
            "calibration": "isotonic",
        },
    }
    (DATA_DIR / "predictor_chosen.json").write_text(json.dumps(chosen_out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n[CHỌN CẤU HÌNH v2] {reason}", flush=True)
    return summary


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    run_all_4_candidates(force=True)
