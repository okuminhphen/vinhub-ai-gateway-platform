r"""Tổng hợp báo cáo reports/router/v2/train_v2.md và kiểm chứng gói E:\Work_Space\irt-router\artifacts\predictor\v2\.

Siêu nhẹ RAM (< 120 MB, KHÔNG import torch) để chạy an toàn trên máy 8 GB RAM.
Quy tắc: KHÔNG chạm 305 câu test, KHÔNG đụng data/router/eval_natural/, KHÔNG ghi đè v1_retrain hay data/router/v1/*.
"""
from __future__ import annotations

import gc
import json
import os
import pickle
import sys
import time
from pathlib import Path
from typing import Any

os.environ["OMP_NUM_THREADS"] = "1"
os.environ["MKL_NUM_THREADS"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["NUMEXPR_NUM_THREADS"] = "1"

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V1_SCRIPTS = ROOT / "scripts" / "router" / "v1"
sys.path.insert(0, str(ROOT / "scripts" / "router"))
sys.path.insert(0, str(V1_SCRIPTS))

import lightgbm as lgb  # noqa: E402
import numpy as np  # noqa: E402
import pyarrow.parquet as pq  # noqa: E402
import scipy.special  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402

import evaluate as EVAL_MOD  # noqa: E402
from request_utils import C4_COLS, V1_31_COLS, transform_feature_matrix  # noqa: E402

V1_GATEWAY_DIR = ROOT / "data" / "gateway" / "v1"
V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
V2_ROUTER_DIR = ROOT / "data" / "router" / "v2"
ARTIFACT_V1_DIR = Path(r"E:\Work_Space\irt-router\artifacts\predictor\v1_retrain")
ARTIFACT_V2_DIR = Path(r"E:\Work_Space\irt-router\artifacts\predictor\v2")
REPORT_PATH = ROOT / "reports" / "router" / "v2" / "train_v2.md"
SUMMARY_JSON_PATH = V2_ROUTER_DIR / "comparison_v1_vs_v2.json"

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


def _p_from_irt_heads(pg: np.ndarray, b: np.ndarray, log_a: np.ndarray, theta_3d: np.ndarray) -> np.ndarray:
    a = np.exp(np.clip(log_a, -10.0, 10.0))
    z = a[:, None, None] * (theta_3d - b[:, None, None])
    sig = scipy.special.expit(z)
    pg_norm = pg / np.maximum(pg.sum(axis=1, keepdims=True), 1e-12)
    return np.einsum("ig,img->im", pg_norm, sig)


def _blank_all_c4(f_mat: np.ndarray, cols: list[str]) -> np.ndarray:
    out = f_mat.copy()
    for j, cname in enumerate(cols):
        if cname in C4_COLS:
            out[:, j] = 1.0 if cname in ("c4_dom_chung", "c4_uc_khong_ro") else 0.0
    return out


def _eval_slice_light(
    P_slice: np.ndarray,
    pg_slice: np.ndarray,
    b_slice: np.ndarray,
    la_slice: np.ndarray,
    x_mask: np.ndarray,
    y_grp: np.ndarray,
    Y_mat: np.ndarray,
    cost_mat: np.ndarray,
    ord_cols: np.ndarray,
    order_cheap: list[str],
    true_b_grm: np.ndarray,
    true_a_grm: np.ndarray,
    true_la_grm: np.ndarray,
    true_b_2pl: np.ndarray,
    true_a_2pl: np.ndarray,
    true_la_2pl: np.ndarray,
) -> dict[str, Any]:
    Yx = Y_mat[x_mask]
    Px = np.clip(P_slice[x_mask], 1e-6, 1.0 - 1e-6)
    ll_point = float(-np.mean(Yx * np.log(Px) + (1.0 - Yx) * np.log(1.0 - Px)))

    pg_x = np.clip(pg_slice[x_mask].astype(np.float64), 1e-15, 1.0)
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
        per_group_acc[gname] = {"n": n_g, "correct": n_ok, "acc": float(n_ok / max(n_g, 1))}

    bx = b_slice[x_mask].astype(np.float64)
    lax = la_slice[x_mask].astype(np.float64)
    ax = np.exp(lax)

    P_ord = P_slice[x_mask][:, ord_cols]
    Y_ord = Yx[:, ord_cols]
    C_ord = cost_mat[x_mask][:, ord_cols]
    single_st = {m: {"acc": float(np.mean(Y_ord[:, col])), "cost": float(np.mean(C_ord[:, col]))} for col, m in enumerate(order_cheap)}
    cheap_m = min(order_cheap, key=lambda m: (single_st[m]["cost"], m))
    strong_m = max(order_cheap, key=lambda m: (single_st[m]["acc"], -single_st[m]["cost"]))
    fb_col = np.argmax(P_ord, axis=1)
    r_idx = np.arange(len(P_ord))
    pts = []
    for tau in TAUS_SWEEP:
        ge = P_ord >= tau
        ch = np.where(np.any(ge, axis=1), np.argmax(ge, axis=1), fb_col)
        pts.append((float(np.mean(C_ord[r_idx, ch])), float(np.mean(Y_ord[r_idx, ch]))))
    apgr_real, _ = EVAL_MOD.apgr(pts, single_st[cheap_m]["cost"], single_st[strong_m]["cost"], single_st[cheap_m]["acc"], single_st[strong_m]["acc"])

    return {
        "n_eval_x_items": int(x_mask.sum()),
        "group_acc": grp_acc,
        "group_log_loss": grp_ll,
        "per_group_acc": per_group_acc,
        "b_mae": float(np.mean(np.abs(bx - true_b_grm))),
        "b_rmse": float(np.sqrt(np.mean((bx - true_b_grm) ** 2))),
        "a_mae": float(np.mean(np.abs(ax - true_a_grm))),
        "a_rmse": float(np.sqrt(np.mean((ax - true_a_grm) ** 2))),
        "log_a_mae": float(np.mean(np.abs(lax - true_la_grm))),
        "b_mae_vs_2pl": float(np.mean(np.abs(bx - true_b_2pl))),
        "b_rmse_vs_2pl": float(np.sqrt(np.mean((bx - true_b_2pl) ** 2))),
        "a_mae_vs_2pl": float(np.mean(np.abs(ax - true_a_2pl))),
        "a_rmse_vs_2pl": float(np.sqrt(np.mean((ax - true_a_2pl) ** 2))),
        "log_a_mae_vs_2pl": float(np.mean(np.abs(lax - true_la_2pl))),
        "log_loss": ll_point,
        "apgr_oof_real": float(apgr_real),
    }


def compute_v1_retrain_strict_oof() -> dict[str, Any]:
    base_ids: list[str] = json.loads((V2_ROUTER_DIR / "base_train_ids.json").read_text(encoding="utf-8"))
    N_base = len(base_ids)
    folds_base_dict = json.loads((V2_ROUTER_DIR / "folds_base.json").read_text(encoding="utf-8"))
    fold_base_arr = np.array([int(folds_base_dict[it]) for it in base_ids], dtype=np.int64)

    group_to_idx = {g: j for j, g in enumerate(GROUPS)}
    op_by_id: dict[str, int] = {}
    for line in (V1_GATEWAY_DIR / "requests.jsonl").open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["split"] == "train":
            op_by_id[r["id"]] = group_to_idx[r["provenance"]["irt_operation"]]
    y_grp_base = np.array([op_by_id[it] for it in base_ids], dtype=np.int64)
    del op_by_id

    v1_all_ids = json.loads((V1_ROUTER_DIR / "ids.json").read_text(encoding="utf-8"))
    v1_pos = {it: idx for idx, it in enumerate(v1_all_ids)}
    tr_in_v1 = np.array([v1_pos[it] for it in base_ids], dtype=np.int64)
    del v1_all_ids, v1_pos

    v1_arr = np.load(V1_ROUTER_DIR / "emb" / "A2_e5_small.npy", mmap_mode="r")
    emb_orig = np.array(v1_arr[tr_in_v1], dtype=np.float32, copy=True)
    del v1_arr
    emb_rew = np.load(V2_ROUTER_DIR / "emb" / "A2_e5_small_rewritten.npy").astype(np.float32, copy=False)

    cols = list(V1_31_COLS) + list(C4_COLS)
    tbl = pq.read_table(V2_ROUTER_DIR / "features_v2.parquet", columns=["id"] + cols)
    id_col = tbl.column("id").to_pylist()
    row_pos = {rid: idx for idx, rid in enumerate(id_col)}
    orig_idx = [row_pos[it] for it in base_ids]
    rew_idx = [row_pos[f"{it}__rew"] for it in base_ids]
    mat_7120 = np.column_stack([tbl.column(c).to_numpy() for c in cols]).astype(np.float64)
    del tbl, id_col, row_pos
    f_orig = transform_feature_matrix(mat_7120[orig_idx], cols)
    f_rew = transform_feature_matrix(mat_7120[rew_idx], cols)
    del mat_7120
    f_orig_nm = _blank_all_c4(f_orig, cols)
    f_rew_nm = _blank_all_c4(f_rew, cols)
    gc.collect()

    v1_oof_rec = json.loads((V1_ROUTER_DIR / "oof" / "D_fast_B1_C4_lgbm_iso.json").read_text(encoding="utf-8"))
    v1_oof_npz = np.load(V1_ROUTER_DIR / "oof" / "D_fast_B1_C4_lgbm_iso.npz")
    hps_by_fold = {int(h["fold"]): h for h in v1_oof_rec["chosen_hparams"]}

    v1_theta_oof = np.full((N_base, len(MODELS_12), len(GROUPS)), np.nan, dtype=np.float64)
    pg_orig = np.full((N_base, 6), np.nan, dtype=np.float64)
    b_orig = np.full(N_base, np.nan, dtype=np.float64)
    la_orig = np.full(N_base, np.nan, dtype=np.float64)
    pg_rew = np.full((N_base, 6), np.nan, dtype=np.float64)
    b_rew = np.full(N_base, np.nan, dtype=np.float64)
    la_rew = np.full(N_base, np.nan, dtype=np.float64)
    pg_orig_nm = np.full((N_base, 6), np.nan, dtype=np.float64)
    b_orig_nm = np.full(N_base, np.nan, dtype=np.float64)
    la_orig_nm = np.full(N_base, np.nan, dtype=np.float64)
    pg_rew_nm = np.full((N_base, 6), np.nan, dtype=np.float64)
    b_rew_nm = np.full(N_base, np.nan, dtype=np.float64)
    la_rew_nm = np.full(N_base, np.nan, dtype=np.float64)

    for k in range(5):
        hp = hps_by_fold[k]
        v1_fk = json.loads((V1_ROUTER_DIR / "irt_folds" / f"fold_{k}.json").read_text(encoding="utf-8"))
        fk_items = v1_fk["items"]
        th_mat = np.empty((len(MODELS_12), len(GROUPS)), dtype=np.float64)
        for mj, m in enumerate(MODELS_12):
            for gj, g in enumerate(GROUPS):
                th_mat[mj, gj] = float(v1_fk["theta"][m][g])
        v1_theta_oof[fold_base_arr == k] = th_mat

        otr = np.where(fold_base_arr != k)[0]
        ova = np.where(fold_base_arr == k)[0]

        pca_out = PCA(n_components=64, random_state=42 + k)
        e_otr = pca_out.fit_transform(emb_orig[otr])
        x_otr = np.hstack([e_otr, f_orig[otr]]).astype(np.float32)

        b_otr = np.array([float(fk_items[base_ids[i]]["b"]) for i in otr], dtype=np.float64)
        la_otr = np.array([float(fk_items[base_ids[i]]["log_a"]) for i in otr], dtype=np.float64)
        del v1_fk, fk_items

        clf_o = lgb.LGBMClassifier(
            objective="multiclass", num_class=6, n_estimators=int(hp["n_est_g"]), learning_rate=0.05,
            num_leaves=31, min_child_samples=20, subsample=0.8, colsample_bytree=0.8,
            n_jobs=1, random_state=42 + k, verbose=-1,
        ).fit(x_otr, y_grp_base[otr])
        rb_o = lgb.LGBMRegressor(
            n_estimators=int(hp["n_est_b"]), learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=142 + k, verbose=-1,
        ).fit(x_otr, b_otr)
        ra_o = lgb.LGBMRegressor(
            n_estimators=int(hp["n_est_a"]), learning_rate=0.05, num_leaves=31, min_child_samples=20,
            subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=242 + k, verbose=-1,
        ).fit(x_otr, la_otr)

        e_ova_orig = pca_out.transform(emb_orig[ova])
        e_ova_rew = pca_out.transform(emb_rew[ova])

        for e_v, f_v, pg_d, b_d, la_d in (
            (e_ova_orig, f_orig[ova], pg_orig, b_orig, la_orig),
            (e_ova_rew, f_rew[ova], pg_rew, b_rew, la_rew),
            (e_ova_orig, f_orig_nm[ova], pg_orig_nm, b_orig_nm, la_orig_nm),
            (e_ova_rew, f_rew_nm[ova], pg_rew_nm, b_rew_nm, la_rew_nm),
        ):
            xv = np.hstack([e_v, f_v]).astype(np.float32)
            pg_d[ova] = clf_o.predict_proba(xv)
            b_d[ova] = rb_o.predict(xv)
            la_d[ova] = np.clip(ra_o.predict(xv), -2.5, 2.5)

        del clf_o, rb_o, ra_o, pca_out, x_otr
        gc.collect()

    del emb_orig, emb_rew, f_orig, f_rew, f_orig_nm, f_rew_nm
    gc.collect()

    valid = fold_base_arr >= 0
    assert np.allclose(pg_orig[valid], v1_oof_npz["p_group"][valid], atol=1e-5)
    assert np.allclose(b_orig[valid], v1_oof_npz["b"][valid], atol=1e-5)
    assert np.allclose(la_orig[valid], v1_oof_npz["log_a"][valid], atol=1e-5)

    ccl = np.load(V1_ROUTER_DIR / "cell_cost_latency.npz", allow_pickle=False)
    ccl_models = [str(x) for x in ccl["models"].tolist()]
    col_map = np.array([ccl_models.index(m) for m in MODELS_12], dtype=np.int64)
    Y_mat = ccl["pass_mat"][tr_in_v1][:, col_map].astype(np.float64)
    real_mask = ccl["has_real_cell"][tr_in_v1][:, col_map].astype(bool)
    cost_mat = ccl["cost_usd_mat"][tr_in_v1][:, col_map].astype(np.float64)
    x_mask = np.all(real_mask, axis=1)
    del ccl

    P_raw_orig = _p_from_irt_heads(pg_orig, b_orig, la_orig, v1_theta_oof)
    P_raw_rew = _p_from_irt_heads(pg_rew, b_rew, la_rew, v1_theta_oof)
    P_raw_orig_nm = _p_from_irt_heads(pg_orig_nm, b_orig_nm, la_orig_nm, v1_theta_oof)
    P_raw_rew_nm = _p_from_irt_heads(pg_rew_nm, b_rew_nm, la_rew_nm, v1_theta_oof)

    P_cal_orig = np.full_like(P_raw_orig, np.nan)
    P_cal_rew = np.full_like(P_raw_rew, np.nan)
    P_cal_orig_nm = np.full_like(P_raw_orig_nm, np.nan)
    P_cal_rew_nm = np.full_like(P_raw_rew_nm, np.nan)

    for k in range(5):
        tr_r = (fold_base_arr != k) & (fold_base_arr >= 0)
        va_r = fold_base_arr == k
        m_tr = real_mask[tr_r]
        iso = IsotonicRegression(y_min=1e-4, y_max=1.0 - 1e-4, out_of_bounds="clip")
        iso.fit(np.clip(P_raw_orig[tr_r][m_tr], 1e-6, 1.0 - 1e-6), Y_mat[tr_r][m_tr].astype(np.int64))
        for src_p, dst_p in (
            (P_raw_orig, P_cal_orig),
            (P_raw_rew, P_cal_rew),
            (P_raw_orig_nm, P_cal_orig_nm),
            (P_raw_rew_nm, P_cal_rew_nm),
        ):
            p_va = np.clip(src_p[va_r], 1e-6, 1.0 - 1e-6)
            dst_p[va_r] = iso.predict(p_va.ravel()).reshape(p_va.shape)

    assert np.allclose(P_cal_orig[valid], v1_oof_npz["P"][valid], atol=1e-5)

    cost_table = json.loads((V1_ROUTER_DIR / "cost_latency_table.json").read_text(encoding="utf-8"))
    order_cheap = list(cost_table["order_cheap_to_expensive_12"])
    m2i = {m: j for j, m in enumerate(MODELS_12)}
    ord_cols = np.array([m2i[m] for m in order_cheap], dtype=np.int64)

    grm_items = json.loads((V2_ROUTER_DIR / "irt_grm_params.json").read_text(encoding="utf-8"))["items"]
    tb_grm = np.array([float(grm_items[it]["b"]) for it in base_ids])[x_mask]
    ta_grm = np.array([float(grm_items[it]["a"]) for it in base_ids])[x_mask]
    tla_grm = np.log(np.maximum(ta_grm, 1e-12))
    del grm_items

    irt1_items = json.loads((V1_ROUTER_DIR / "irt_params.json").read_text(encoding="utf-8"))["items"]
    tb_2pl = np.array([float(irt1_items[it]["b"]) for it in base_ids])[x_mask]
    ta_2pl = np.array([float(irt1_items[it]["a"]) for it in base_ids])[x_mask]
    tla_2pl = np.log(np.maximum(ta_2pl, 1e-12))
    del irt1_items

    common_kw = dict(
        x_mask=x_mask,
        y_grp=y_grp_base,
        Y_mat=Y_mat,
        cost_mat=cost_mat,
        ord_cols=ord_cols,
        order_cheap=order_cheap,
        true_b_grm=tb_grm,
        true_a_grm=ta_grm,
        true_la_grm=tla_grm,
        true_b_2pl=tb_2pl,
        true_a_2pl=ta_2pl,
        true_la_2pl=tla_2pl,
    )
    return {
        "n_features": 52,
        "oof_orig": _eval_slice_light(P_cal_orig, pg_orig, b_orig, la_orig, **common_kw),
        "oof_rewritten": _eval_slice_light(P_cal_rew, pg_rew, b_rew, la_rew, **common_kw),
        "oof_orig_nometa": _eval_slice_light(P_cal_orig_nm, pg_orig_nm, b_orig_nm, la_orig_nm, **common_kw),
        "oof_rewritten_nometa": _eval_slice_light(P_cal_rew_nm, pg_rew_nm, b_rew_nm, la_rew_nm, **common_kw),
        "train_time_s": v1_oof_rec.get("train_time_s"),
    }


def extract_feature_importances(pkg_dir: Path) -> dict[str, Any]:
    sc = json.loads((pkg_dir / "feature_scaler.json").read_text(encoding="utf-8"))
    with (pkg_dir / "lgbm_bundle.pkl").open("rb") as fp:
        bnd = pickle.load(fp)
    base_cols = list(sc["base_feature_cols"])
    names = [f"emb_pca{i}" for i in range(64)] + base_cols

    out: dict[str, Any] = {"feature_names": names, "base_cols": base_cols}
    for mkey in ("clf_g", "reg_b", "reg_a"):
        bst = bnd[mkey].booster_
        gain = bst.feature_importance(importance_type="gain").astype(np.float64)
        split = bst.feature_importance(importance_type="split").astype(np.int64)
        tot_g = max(float(gain.sum()), 1e-12)
        gain_pct = 100.0 * gain / tot_g

        pca_share = float(gain_pct[:64].sum())
        non_c4_share = float(sum(gain_pct[64 + i] for i, c in enumerate(base_cols) if c not in C4_COLS))
        c4_share = float(sum(gain_pct[64 + i] for i, c in enumerate(base_cols) if c in C4_COLS))

        order = np.argsort(-gain_pct)
        ranks = {names[idx]: int(r + 1) for r, idx in enumerate(order)}
        by_name = {
            names[idx]: {
                "rank": ranks[names[idx]],
                "gain_pct": float(gain_pct[idx]),
                "split": int(split[idx]),
            }
            for idx in range(len(names))
        }
        top15 = [
            {
                "rank": int(r + 1),
                "feature": names[idx],
                "gain_pct": float(gain_pct[idx]),
                "split": int(split[idx]),
            }
            for r, idx in enumerate(order[:15])
        ]
        out[mkey] = {
            "pca_gain_pct": pca_share,
            "struct_gain_pct": non_c4_share,
            "c4_gain_pct": c4_share,
            "top15": top15,
            "by_name": by_name,
        }
    return out


def verify_exported_package() -> dict[str, Any]:
    req_files = [
        "calibrator.json",
        "config.json",
        "feature_scaler.json",
        "irt_grm_params.json",
        "irt_params.json",
        "lgbm_bundle.pkl",
        "predictor_chosen.json",
    ]
    for fn in req_files:
        p = ARTIFACT_V2_DIR / fn
        assert p.exists() and p.stat().st_size > 0, f"Thiếu file trong artifacts/predictor/v2: {p}"

    cfg = json.loads((ARTIFACT_V2_DIR / "config.json").read_text(encoding="utf-8"))
    sc = json.loads((ARTIFACT_V2_DIR / "feature_scaler.json").read_text(encoding="utf-8"))
    cal = json.loads((ARTIFACT_V2_DIR / "calibrator.json").read_text(encoding="utf-8"))
    with (ARTIFACT_V2_DIR / "lgbm_bundle.pkl").open("rb") as fp:
        bnd = pickle.load(fp)

    n_feat = len(sc["base_feature_cols"])
    dummy_emb = np.zeros((1, 384), dtype=np.float32)
    dummy_f = np.zeros((1, n_feat), dtype=np.float32)
    x = np.hstack([bnd["pca"].transform(dummy_emb), dummy_f]).astype(np.float32)
    pg = bnd["clf_g"].predict_proba(x)[0]
    b_val = float(bnd["reg_b"].predict(x)[0])
    la_val = float(bnd["reg_a"].predict(x)[0])
    assert pg.shape == (6,) and abs(float(pg.sum()) - 1.0) < 1e-5
    assert np.isfinite(b_val) and np.isfinite(la_val)
    assert np.all(np.diff(np.asarray(cal["y_thresholds"], dtype=np.float64)) >= -1e-12)
    return {
        "files": req_files,
        "version": cfg["version"],
        "exp_name": cfg["exp_name"],
        "n_features": n_feat,
        "lgbm_in_dim": int(x.shape[1]),
    }


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.perf_counter()

    v1_res = compute_v1_retrain_strict_oof()
    ablation = json.loads((V2_ROUTER_DIR / "ablation_4configs.json").read_text(encoding="utf-8"))
    chosen_key: str = ablation["chosen_spec_key"]
    cands: dict[str, dict[str, Any]] = ablation["candidates"]
    v2_chosen = cands[chosen_key]

    fi_v1 = extract_feature_importances(ARTIFACT_V1_DIR)
    fi_v2 = extract_feature_importances(ARTIFACT_V2_DIR)
    pkg_check = verify_exported_package()

    prep_meta = json.loads((V2_ROUTER_DIR / "prepare_meta.json").read_text(encoding="utf-8"))
    emb_meta = json.loads((V2_ROUTER_DIR / "emb" / "A2_e5_small_rewritten.meta.json").read_text(encoding="utf-8"))
    exp_meta = json.loads((V2_ROUTER_DIR / "export_meta.json").read_text(encoding="utf-8"))
    cfg_v1 = json.loads((ARTIFACT_V1_DIR / "config.json").read_text(encoding="utf-8"))
    cfg_v2 = json.loads((ARTIFACT_V2_DIR / "config.json").read_text(encoding="utf-8"))

    t_prep = float(prep_meta["total_prepare_time_s"])
    t_emb = float(emb_meta["load_time_s"]) + float(emb_meta["encode_new_time_s"])
    t_cv4 = float(ablation["total_4candidates_cv_time_s"])
    t_exp = float(exp_meta["export_time_s"])
    t_rep = round(time.perf_counter() - t0, 2)
    t_total = round(t_prep + t_emb + t_cv4 + t_exp + t_rep, 2)

    summary_out = {
        "chosen_spec_key": chosen_key,
        "chosen_config": ablation["chosen_config"],
        "selection_reason": ablation["reason"],
        "v1_retrain": v1_res,
        "v2_candidates": {
            k: {
                "n_features": cands[k]["n_features"],
                "oof_orig": cands[k]["oof_orig"],
                "oof_rewritten": cands[k]["oof_rewritten"],
                "oof_orig_nometa": cands[k]["oof_orig_nometa"],
                "oof_rewritten_nometa": cands[k]["oof_rewritten_nometa"],
                "train_time_s": cands[k]["train_time_s"],
            }
            for k in ("C0", "C1", "C2", "C3")
        },
        "runtime_seconds": {
            "step3_prepare_s": t_prep,
            "step3_embed_rewritten_s": round(t_emb, 2),
            "cv_4configs_oof_s": t_cv4,
            "final_train_export_s": t_exp,
            "report_eval_s": t_rep,
            "total_s": t_total,
        },
        "package_verification": pkg_check,
    }
    SUMMARY_JSON_PATH.write_text(json.dumps(summary_out, ensure_ascii=False, indent=2), encoding="utf-8")

    v1_o, v1_r = v1_res["oof_orig"], v1_res["oof_rewritten"]
    v2_o, v2_r = v2_chosen["oof_orig"], v2_chosen["oof_rewritten"]

    lines: list[str] = []
    lines.append(f"# Báo cáo Huấn luyện Bộ đoán `v2` cho Router IRT (Đã chọn `{chosen_key}` — `{ablation['chosen_config']}`)")
    lines.append("")
    lines.append("## 1. Thiết lập huấn luyện & Quy tắc chọn cấu hình")
    lines.append("")
    lines.append("- **Dữ liệu huấn luyện**: chỉ lấy `split = train` gồm **3.560** câu gốc (`data/gateway/v1/requests.jsonl`, dùng lại embedding `data/router/v1/emb/A2_e5_small.npy`) + **3.560** câu viết lại đã bỏ dấu vân tay (`data/router/v2_rewrite/requests_rewritten.jsonl`, embedding lưu tại `data/router/v2/emb/A2_e5_small_rewritten.npy` kèm `A2_e5_small_rewritten.ids.json`) = **7.120** bản ghi train.")
    lines.append("- **Chia fold chống rò**: giữ nguyên 5 fold `data/router/v1/folds_x.json` (`1.987` câu X chia 5 fold `StratifiedGroupKFold`, `1.573` câu Y ở train trừ câu trùng `group_id`, `seed = 42`). Bản viết lại **luôn nằm cùng fold** với bản gốc (cả outer 5-fold lẫn inner early-stopping split).")
    lines.append("- **Nhãn IRT mới**: $b, a, \\theta$ lấy từ GRM 3 bậc (`data/router/v2/irt_grm_params.json`, $b$ là ngưỡng đạt bậc 2; trong CV dùng 5 bản fit GRM 3 bậc chống rò `data/router/v2/irt_folds/fold_0..4.json`). Không dùng `data/router/v1/irt_params.json`.")
    lines.append("- **Kiến trúc cố định**: `intfloat/multilingual-e5-small` (B1, 512 token) + `PCA-64` + `LightGBM` (`clf_g`, `reg_b`, `reg_a`) + hiệu chỉnh `isotonic`.")
    lines.append("- **4 cấu hình đặc trưng đối chiếu trên 5-fold OOF**:")
    lines.append("  - **`C0` (52 đặc trưng)**: đủ 52 đặc trưng như `v1_retrain` (`31` đặc trưng v1 + `21` `c4_*`), xóa ngẫu nhiên 20% metadata `c4_*` khi train.")
    lines.append("  - **`C1` (45 đặc trưng)**: như `C0` nhưng bỏ 7 đặc trưng hình thức (`n_lines`, `n_paragraphs`, `first_para_chars`, `longest_block_chars`, `has_choices`, `n_choices`, `choices_chars`) và mọi `c3_*`, xóa 20% `c4_*` khi train.")
    lines.append("  - **`C2` (24 đặc trưng)**: như `C1` và bỏ hẳn mọi `c4_*` (`meta.domain`/`meta.use_case`).")
    lines.append("  - **`C3` (13 đặc trưng)**: chỉ `PCA-64` embedding + đặc trưng tools (`n_tools`, `tools_json_chars`, `n_tool_params_total`, `n_tool_params_max`, `n_tool_required_params_total`, `c1_*`) + `log_n_tokens`.")
    lines.append("- **Tuân thủ quy tắc cấm**: **0** câu `split = test` (305 câu gốc + 305 câu viết lại) được chạm; không đụng `data/router/eval_natural/`; không ghi đè `v1_retrain` hay `data/router/v1/*`; không gọi API.")
    lines.append("")

    lines.append("## 2. Kết quả 4 cấu hình (`C0`..`C3`) và `v1_retrain` trên 5-fold OOF (`1.987` câu X)")
    lines.append("")
    lines.append("### 2.1. Bảng tổng hợp OOF tách riêng **Bản gốc** và **Bản viết lại**")
    lines.append("")
    lines.append("| Tập OOF (`1.987` câu X) | Cấu hình | Số đặc trưng | Độ đúng nhóm | **Log-loss nhóm** | MAE($b$) | RMSE($b$) | MAE($a$) | RMSE($a$) | MAE($\\log a$) | Cell LL | APGR |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

    def _fmt_row(split_name: str, label: str, n_f: int, m: dict[str, Any], bold: bool = False) -> str:
        b = "**" if bold else ""
        return (
            f"| {split_name} | {b}{label}{b} | {n_f} | {b}{m['group_acc']*100:.2f}%{b} | {b}{m['group_log_loss']:.4f}{b} | "
            f"{m['b_mae']:.4f} | {m['b_rmse']:.4f} | {m['a_mae']:.4f} | {m['a_rmse']:.4f} | {m['log_a_mae']:.4f} | "
            f"{m['log_loss']:.4f} | {m['apgr_oof_real']:.4f} |"
        )

    lines.append(_fmt_row("Bản gốc", "`v1_retrain`", 52, v1_o))
    for k in ("C0", "C1", "C2", "C3"):
        lbl = f"`v2 {k}` *(CHỌN)*" if k == chosen_key else f"`v2 {k}`"
        lines.append(_fmt_row("Bản gốc", lbl, cands[k]["n_features"], cands[k]["oof_orig"], bold=(k == chosen_key)))

    lines.append(_fmt_row("**Bản viết lại**", "`v1_retrain`", 52, v1_r))
    for k in ("C0", "C1", "C2", "C3"):
        lbl = f"`v2 {k}` *(CHỌN)*" if k == chosen_key else f"`v2 {k}`"
        lines.append(_fmt_row("**Bản viết lại**", lbl, cands[k]["n_features"], cands[k]["oof_rewritten"], bold=(k == chosen_key)))

    lines.append("")
    lines.append(
        f"*(Chú thích: sai số $b, a$ ở bảng trên đo thống nhất so với nhãn GRM 3 bậc `irt_grm_params.json`. "
        f"Nếu đo `v1_retrain` so với chính nhãn 2PL cũ `irt_params.json`: trên bản gốc `MAE(b)={v1_o['b_mae_vs_2pl']:.4f}`, "
        f"`RMSE(b)={v1_o['b_rmse_vs_2pl']:.4f}`, `MAE(a)={v1_o['a_mae_vs_2pl']:.4f}`, `RMSE(a)={v1_o['a_rmse_vs_2pl']:.4f}`; "
        f"trên bản viết lại `MAE(b)={v1_r['b_mae_vs_2pl']:.4f}`, `RMSE(b)={v1_r['b_rmse_vs_2pl']:.4f}`, "
        f"`MAE(a)={v1_r['a_mae_vs_2pl']:.4f}`, `RMSE(a)={v1_r['a_rmse_vs_2pl']:.4f}`.)*"
    )
    lines.append("")

    lines.append("### 2.2. Đối chiếu OOF khi **request không kèm metadata** (`domain='chung'`, `use_case='khong_ro'`)")
    lines.append("")
    lines.append("| Tập OOF (không metadata) | Cấu hình | Số đặc trưng | Độ đúng nhóm | Log-loss nhóm | MAE($b$) | MAE($a$) | Cell LL | APGR |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    lines.append(
        f"| Bản gốc (không meta) | `v1_retrain` | 52 | {v1_res['oof_orig_nometa']['group_acc']*100:.2f}% | "
        f"{v1_res['oof_orig_nometa']['group_log_loss']:.4f} | {v1_res['oof_orig_nometa']['b_mae']:.4f} | "
        f"{v1_res['oof_orig_nometa']['a_mae']:.4f} | {v1_res['oof_orig_nometa']['log_loss']:.4f} | "
        f"{v1_res['oof_orig_nometa']['apgr_oof_real']:.4f} |"
    )
    for k in ("C0", "C1", "C2", "C3"):
        m = cands[k]["oof_orig_nometa"]
        b = "**" if k == chosen_key else ""
        lines.append(
            f"| Bản gốc (không meta) | {b}`v2 {k}`{b} | {cands[k]['n_features']} | {b}{m['group_acc']*100:.2f}%{b} | "
            f"{b}{m['group_log_loss']:.4f}{b} | {m['b_mae']:.4f} | {m['a_mae']:.4f} | {m['log_loss']:.4f} | {m['apgr_oof_real']:.4f} |"
        )
    lines.append(
        f"| **Bản viết lại (không meta)** | `v1_retrain` | 52 | {v1_res['oof_rewritten_nometa']['group_acc']*100:.2f}% | "
        f"{v1_res['oof_rewritten_nometa']['group_log_loss']:.4f} | {v1_res['oof_rewritten_nometa']['b_mae']:.4f} | "
        f"{v1_res['oof_rewritten_nometa']['a_mae']:.4f} | {v1_res['oof_rewritten_nometa']['log_loss']:.4f} | "
        f"{v1_res['oof_rewritten_nometa']['apgr_oof_real']:.4f} |"
    )
    for k in ("C0", "C1", "C2", "C3"):
        m = cands[k]["oof_rewritten_nometa"]
        b = "**" if k == chosen_key else ""
        lines.append(
            f"| **Bản viết lại (không meta)** | {b}`v2 {k}`{b} | {cands[k]['n_features']} | {b}{m['group_acc']*100:.2f}%{b} | "
            f"{b}{m['group_log_loss']:.4f}{b} | {m['b_mae']:.4f} | {m['a_mae']:.4f} | {m['log_loss']:.4f} | {m['apgr_oof_real']:.4f} |"
        )
    lines.append("")

    lines.append("### 2.3. Quyết định chọn cấu hình xuất bản `v2`")
    lines.append("")
    lines.append(f"- **Quy tắc chọn**: `{ablation['selection_rule']}`")
    lines.append(f"- **Kết quả chọn**: **{ablation['reason']}**")
    lines.append(
        f"- **Số cây LightGBM bản cuối của `v2` (`{chosen_key}`)** (trung vị 5 fold): "
        f"`(n_est_g={cfg_v2['architecture']['n_est_g']}, n_est_b={cfg_v2['architecture']['n_est_b']}, n_est_a={cfg_v2['architecture']['n_est_a']})` "
        f"(so với `v1_retrain`: `({cfg_v1['architecture']['n_est_g']}, {cfg_v1['architecture']['n_est_b']}, {cfg_v1['architecture']['n_est_a']})`)."
    )
    lines.append("")

    lines.append("## 3. Độ đúng nhóm theo từng nhóm hành vi trên OOF (`1.987` câu X)")
    lines.append("")
    lines.append("### 3.1. Trên **Bản viết lại** (`1.987` câu X viết lại)")
    lines.append("")
    lines.append("| Nhóm hành vi | Số câu X ($n$) | `v1_retrain` | `v2 C0` (52) | `v2 C1` (45) | `v2 C2` (24) | `v2 C3` (13) | $\\Delta$ (`v2 chọn - v1`) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for g in GROUPS:
        n_g = v2_r["per_group_acc"][g]["n"]
        av1 = v1_r["per_group_acc"][g]["acc"] * 100.0
        ac = {k: cands[k]["oof_rewritten"]["per_group_acc"][g]["acc"] * 100.0 for k in ("C0", "C1", "C2", "C3")}
        cells = [f"**{ac[k]:.2f}%**" if k == chosen_key else f"{ac[k]:.2f}%" for k in ("C0", "C1", "C2", "C3")]
        lines.append(
            f"| **{g}** | {n_g} | {av1:.2f}% | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | `{ac[chosen_key] - av1:+.2f}` đ% |"
        )
    tot_cells_r = [
        f"**{cands[k]['oof_rewritten']['group_acc']*100:.2f}%**" if k == chosen_key else f"{cands[k]['oof_rewritten']['group_acc']*100:.2f}%"
        for k in ("C0", "C1", "C2", "C3")
    ]
    lines.append(
        f"| **Tổng (`1.987` câu)** | **1987** | **{v1_r['group_acc']*100:.2f}%** | {tot_cells_r[0]} | {tot_cells_r[1]} | "
        f"{tot_cells_r[2]} | {tot_cells_r[3]} | **`{(v2_r['group_acc'] - v1_r['group_acc'])*100:+.2f}` đ%** |"
    )
    lines.append("")

    lines.append("### 3.2. Trên **Bản gốc** (`1.987` câu X gốc)")
    lines.append("")
    lines.append("| Nhóm hành vi | Số câu X ($n$) | `v1_retrain` | `v2 C0` (52) | `v2 C1` (45) | `v2 C2` (24) | `v2 C3` (13) | $\\Delta$ (`v2 chọn - v1`) |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for g in GROUPS:
        n_g = v2_o["per_group_acc"][g]["n"]
        av1 = v1_o["per_group_acc"][g]["acc"] * 100.0
        ac = {k: cands[k]["oof_orig"]["per_group_acc"][g]["acc"] * 100.0 for k in ("C0", "C1", "C2", "C3")}
        cells = [f"**{ac[k]:.2f}%**" if k == chosen_key else f"{ac[k]:.2f}%" for k in ("C0", "C1", "C2", "C3")]
        lines.append(
            f"| **{g}** | {n_g} | {av1:.2f}% | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} | `{ac[chosen_key] - av1:+.2f}` đ% |"
        )
    tot_cells_o = [
        f"**{cands[k]['oof_orig']['group_acc']*100:.2f}%**" if k == chosen_key else f"{cands[k]['oof_orig']['group_acc']*100:.2f}%"
        for k in ("C0", "C1", "C2", "C3")
    ]
    lines.append(
        f"| **Tổng (`1.987` câu)** | **1987** | **{v1_o['group_acc']*100:.2f}%** | {tot_cells_o[0]} | {tot_cells_o[1]} | "
        f"{tot_cells_o[2]} | {tot_cells_o[3]} | **`{(v2_o['group_acc'] - v1_o['group_acc'])*100:+.2f}` đ%** |"
    )
    lines.append("")

    lines.append(f"## 4. Top 15 đặc trưng quan trọng của `v2` (`{chosen_key}`) so với `v1_retrain`")
    lines.append("")
    lines.append("### 4.1. Cơ cấu tổng `% gain` theo khối đầu vào")
    lines.append("")
    lines.append("| Đầu LightGBM | Phiên bản | 64 chiều PCA Embedding | Đặc trưng số / tools | Đặc trưng metadata `C4` |")
    lines.append("|---|---|---:|---:|---:|")
    for mkey, mlbl in (("clf_g", "Đoán nhóm (`clf_g`)"), ("reg_b", "Đoán độ khó $b$ (`reg_b`)"), ("reg_a", "Đoán $\\log a$ (`reg_a`)")):
        s1, s2 = fi_v1[mkey], fi_v2[mkey]
        lines.append(f"| {mlbl} | `v1_retrain` (52 đặc trưng) | {s1['pca_gain_pct']:.2f}% | {s1['struct_gain_pct']:.2f}% | {s1['c4_gain_pct']:.2f}% |")
        lines.append(
            f"| {mlbl} | **`v2 {chosen_key}` ({len(fi_v2['base_cols'])} đặc trưng)** | "
            f"**{s2['pca_gain_pct']:.2f}%** | **{s2['struct_gain_pct']:.2f}%** | **{s2['c4_gain_pct']:.2f}%** |"
        )
    lines.append("")

    for sub_idx, (mkey, mlbl) in enumerate(
        (("clf_g", "Mô hình đoán nhóm `clf_g`"), ("reg_b", "Mô hình đoán độ khó `reg_b`"), ("reg_a", "Mô hình đoán độ phân biệt `reg_a`")),
        start=2,
    ):
        lines.append(f"### 4.{sub_idx}. Top 15 đặc trưng của `v2` (`{chosen_key}`) ở {mlbl} so với `v1_retrain`")
        lines.append("")
        lines.append("| Hạng `v2` | Đặc trưng | `% Gain` (`v2`) | `Split` (`v2`) | Hạng ở `v1_retrain` | `% Gain` (`v1_retrain`) | `Split` (`v1_retrain`) |")
        lines.append("|---:|---|---:|---:|---:|---:|---:|")
        for row in fi_v2[mkey]["top15"]:
            fn = row["feature"]
            old = fi_v1[mkey]["by_name"].get(fn)
            if old is not None:
                lines.append(
                    f"| {row['rank']} | `{fn}` | **{row['gain_pct']:.2f}%** | {row['split']} | "
                    f"#{old['rank']} | {old['gain_pct']:.2f}% | {old['split']} |"
                )
            else:
                lines.append(
                    f"| {row['rank']} | `{fn}` | **{row['gain_pct']:.2f}%** | {row['split']} | *(không dùng ở v1)* | — | — |"
                )
        lines.append("")

    lines.append("## 5. Thời gian chạy & Đường dẫn đầu ra")
    lines.append("")
    lines.append("| Bước | Script | Thời gian (giây) | Ghi chú |")
    lines.append("|---|---|---:|---|")
    lines.append(f"| 1. Chuẩn bị fold, fit 5 GRM fold & trích đặc trưng | `scripts/router/v2/step3_prepare.py` | `{t_prep:.2f}s` | 7.120 bản ghi train, 5 fold GRM 3 bậc chống rò |")
    lines.append(
        f"| 2. Tính embedding `e5-small` B1 bản viết lại | `scripts/router/v2/step3_embed.py` | `{t_emb:.2f}s` | "
        f"`A2_e5_small_rewritten.npy` (3.560×384), RAM đỉnh `{emb_meta['peak_ram_mb']} MB`; gốc dùng lại v1 |"
    )
    lines.append(f"| 3. Chạy 5-fold OOF cho 4 cấu hình `C0`..`C3` & chọn `{chosen_key}` | `scripts/router/v2/step3_experiments.py` | `{t_cv4:.2f}s` | Tách điểm bản gốc & bản viết lại |")
    lines.append(f"| 4. Train bản cuối `{chosen_key}` (7.120 dòng) & đóng gói `v2` | `scripts/router/v2/step3_export_model.py` | `{t_exp:.2f}s` | Xuất `E:\\Work_Space\\irt-router\\artifacts\\predictor\\v2\\` |")
    lines.append(f"| 5. Tái tạo OOF `v1_retrain`, kiểm chứng gói & xuất báo cáo | `scripts/router/v2/report_train_v2.py` | `{t_rep:.2f}s` | Đối chiếu khớp OOF `v1_retrain` `< 1e-5` |")
    lines.append(f"| **Tổng cộng** | | **`{t_total:.2f}s` (`{t_total/60.0:.2f}` phút)** | 1 tiến trình torch mỗi lúc, `OMP_NUM_THREADS=1` |")
    lines.append("")
    lines.append(
        f"- **Gói mô hình đầu ra**: `E:\\Work_Space\\irt-router\\artifacts\\predictor\\v2\\` "
        f"(`{pkg_check['exp_name']}`, `{pkg_check['n_features']}` đặc trưng + `64` PCA = `{pkg_check['lgbm_in_dim']}` chiều đầu vào LightGBM; "
        f"gồm `{', '.join(pkg_check['files'])}`)."
    )
    lines.append("")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
    print(f"[v2/report] Đã ghi báo cáo -> {REPORT_PATH} ({t_rep:.2f}s)", flush=True)


if __name__ == "__main__":
    main()
