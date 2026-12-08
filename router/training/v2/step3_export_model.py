r"""Bước 3 v2 (Xuất gói mô hình cuối):
  - CHỈ train lại trên toàn bộ 7.120 bản ghi train (3.560 gốc + 3.560 viết lại) cho ĐÚNG CẤU HÌNH ĐÃ ĐƯỢC CHỌN
    trong data/router/v2/predictor_chosen.json (từ 4 cấu hình C0, C1, C2, C3).
  - Nhãn b, a và θ lấy từ data/router/v2/irt_grm_params.json (GRM 3 bậc).
  - Fit isotonic calibrator trên dự đoán OOF của cấu hình được chọn.
  - Xuất gói mô hình ra data/router/v2/final/ và E:\Work_Space\irt-router\artifacts\predictor\v2\
    (cùng cấu trúc file với v1_retrain; TUYỆT ĐỐI KHÔNG ghi đè v1_retrain hay data/router/v1/*).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import pickle
import shutil
import statistics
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
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402

from request_utils import (  # noqa: E402
    V1_LOG1P_COLS,
    transform_feature_matrix,
)
from step3_embed import MODEL_CATALOG  # noqa: E402
from step3_experiments import (  # noqa: E402
    GROUPS,
    MODELS_12,
    blank_c4_metadata_matrix,
    get_train_context,
    load_train_emb,
)

V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
DATA_DIR = ROOT / "data" / "router" / "v2"
FINAL_DIR = DATA_DIR / "final"
ARTIFACT_V2_DIR = Path(r"E:\Work_Space\irt-router\artifacts\predictor\v2")
FORBIDDEN_V1_ARTIFACT_DIR = Path(r"E:\Work_Space\irt-router\artifacts\predictor\v1_retrain").resolve()
FORBIDDEN_V1_DATA_DIR = V1_ROUTER_DIR.resolve()


def _assert_safe_out_dir(p: Path) -> None:
    rp = p.resolve()
    assert rp != FORBIDDEN_V1_ARTIFACT_DIR and FORBIDDEN_V1_ARTIFACT_DIR not in rp.parents, (
        f"CẤM ghi đè v1_retrain: {rp}"
    )
    assert rp != FORBIDDEN_V1_DATA_DIR and FORBIDDEN_V1_DATA_DIR not in rp.parents, (
        f"CẤM ghi đè data/router/v1: {rp}"
    )


def fit_calibrator_on_oof(P_raw_oof: np.ndarray, Y_mat_all: np.ndarray, cal_mask: np.ndarray, method: str) -> dict[str, Any]:
    if method != "isotonic":
        raise ValueError(f"v2 giữ nguyên isotonic, gặp {method}")
    p_tr = np.clip(P_raw_oof[cal_mask], 1e-6, 1.0 - 1e-6)
    y_tr = Y_mat_all[cal_mask].astype(np.int64)
    iso = IsotonicRegression(y_min=1e-4, y_max=1.0 - 1e-4, out_of_bounds="clip")
    iso.fit(p_tr, y_tr)
    return {
        "method": "isotonic",
        "x_thresholds": [float(x) for x in iso.X_thresholds_],
        "y_thresholds": [float(y) for y in iso.y_thresholds_],
    }


def train_and_export_config(
    exp_name: str | None = None,
    out_dir: Path = FINAL_DIR,
    mirror_artifact_dir: Path | None = ARTIFACT_V2_DIR,
) -> dict[str, Any]:
    import lightgbm as lgb

    _assert_safe_out_dir(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()

    chosen_obj = json.loads((DATA_DIR / "predictor_chosen.json").read_text(encoding="utf-8"))
    if not exp_name:
        exp_name = str(chosen_obj["chosen_config"])

    ctx = get_train_context()
    exp_rec = json.loads((DATA_DIR / "oof" / f"{exp_name}.json").read_text(encoding="utf-8"))
    oof_npz = np.load(DATA_DIR / "oof" / f"{exp_name}.npz")

    emb_cfg: str = exp_rec["emb_cfg"]
    base_cols: list[str] = list(exp_rec["feature_cols"])
    feat_groups: list[str] = list(exp_rec.get("feat_groups", []))
    head_type: str = exp_rec["head_type"]
    cal_method: str = exp_rec["calibration"]
    c4_drop_prob = float(exp_rec.get("c4_train_drop_prob", 0.0))
    assert head_type == "lightgbm_pca64"

    emb_tr, emb_meta = load_train_emb(emb_cfg)
    grm_full = json.loads((DATA_DIR / "irt_grm_params.json").read_text(encoding="utf-8"))
    assert grm_full["model_type"] == "grm_shared_grading_thresholds" and int(grm_full["n_buckets"]) == 3
    cost_table = json.loads((V1_ROUTER_DIR / "cost_latency_table.json").read_text(encoding="utf-8"))

    raw_mat = ctx["df_feat"][base_cols].to_numpy(dtype=np.float64)
    f_mat = transform_feature_matrix(raw_mat, base_cols)
    all_feat_cols = list(base_cols)
    assert f_mat.shape == (7120, len(base_cols))

    f64 = f_mat.astype(np.float64)
    mean = f64.mean(axis=0, keepdims=True)
    std = f64.std(axis=0, keepdims=True)
    std = np.where(std > 1e-6, std, 1.0)
    scale = 1.0 / math.sqrt(max(f_mat.shape[1], 1))

    f_mat_train, n_blanked = blank_c4_metadata_matrix(f_mat, base_cols, drop_prob=c4_drop_prob, seed=42)

    hps = exp_rec["chosen_hparams"]
    n_est_g = int(round(statistics.median([h["n_est_g"] for h in hps])))
    n_est_b = int(round(statistics.median([h["n_est_b"] for h in hps])))
    n_est_a = int(round(statistics.median([h["n_est_a"] for h in hps])))

    pca = PCA(n_components=64, random_state=42)
    e_pca = pca.fit_transform(emb_tr)
    X_lgb = np.hstack([e_pca, f_mat_train]).astype(np.float32)

    b_base = np.array([float(grm_full["items"][it]["b"]) for it in ctx["base_ids"]], dtype=np.float64)
    la_base = np.array(
        [float(math.log(max(float(grm_full["items"][it]["a"]), 1e-12))) for it in ctx["base_ids"]],
        dtype=np.float64,
    )
    b_all = np.concatenate([b_base, b_base])
    la_all = np.concatenate([la_base, la_base])

    clf_g = lgb.LGBMClassifier(
        objective="multiclass", num_class=6, n_estimators=n_est_g, learning_rate=0.05,
        num_leaves=31, min_child_samples=20, subsample=0.8, colsample_bytree=0.8,
        n_jobs=1, random_state=42, verbose=-1,
    ).fit(X_lgb, ctx["y_group_idx"])
    reg_b = lgb.LGBMRegressor(
        n_estimators=n_est_b, learning_rate=0.05, num_leaves=31, min_child_samples=20,
        subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=142, verbose=-1,
    ).fit(X_lgb, b_all)
    reg_a = lgb.LGBMRegressor(
        n_estimators=n_est_a, learning_rate=0.05, num_leaves=31, min_child_samples=20,
        subsample=0.8, colsample_bytree=0.8, n_jobs=1, random_state=242, verbose=-1,
    ).fit(X_lgb, la_all)

    with (out_dir / "lgbm_bundle.pkl").open("wb") as fp:
        pickle.dump({"pca": pca, "clf_g": clf_g, "reg_b": reg_b, "reg_a": reg_a}, fp)

    arch_info = {
        "head_type": "lightgbm_pca64",
        "pca_dim": 64,
        "n_features": len(base_cols),
        "n_est_g": n_est_g,
        "n_est_b": n_est_b,
        "n_est_a": n_est_a,
        "c4_metadata_dropout_train": c4_drop_prob,
    }

    _praw = oof_npz["P_raw"].astype(np.float64)
    _cal_mask = ctx["real_mask_all"] & np.isfinite(_praw)
    cal_obj = fit_calibrator_on_oof(np.nan_to_num(_praw, nan=0.5), ctx["Y_mat_all"], _cal_mask, cal_method)
    (out_dir / "calibrator.json").write_text(json.dumps(cal_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    scaler_obj = {
        "feature_cols": all_feat_cols,
        "base_feature_cols": base_cols,
        "feat_groups": feat_groups,
        "log1p_cols": sorted(V1_LOG1P_COLS),
        "mean": [float(x) for x in mean.ravel()],
        "std": [float(x) for x in std.ravel()],
        "feat_scale": float(scale),
        "clip_abs": 8.0,
    }
    (out_dir / "feature_scaler.json").write_text(json.dumps(scaler_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    model_key = emb_meta["model_key"]
    mspec = MODEL_CATALOG[model_key]
    cfg_obj = {
        "version": "v2",
        "created_at": dt.datetime.now().astimezone().isoformat(),
        "exp_name": exp_name,
        "spec_key": exp_rec.get("spec_key"),
        "description": exp_rec["description"],
        "embedding": {
            "emb_cfg": emb_cfg,
            "model_key": model_key,
            "hf_model": mspec["hf_model"],
            "max_length": int(emb_meta.get("max_length", mspec["max_length"])),
            "prefix": mspec["prefix"],
            "pooling": mspec["pooling"],
            "trust_remote_code": mspec["trust_remote_code"],
            "b_mode": emb_meta["b_mode"],
            "dim": int(emb_tr.shape[1]),
            "preferred_backend": "torch",
        },
        "architecture": arch_info,
        "calibration_method": cal_method,
        "irt_source": "data/router/v2/irt_grm_params.json",
        "n_train_items": len(ctx["base_ids"]),
        "n_train_rows_with_rewrites": len(ctx["all_ids"]),
        "n_train_c4_blanked_rows": n_blanked,
        "groups": GROUPS,
        "models": MODELS_12,
        "order_cheap_to_expensive": cost_table["order_cheap_to_expensive_12"],
        "theta": grm_full["theta"],
        "new_models": grm_full.get("new_models", {}),
    }
    (out_dir / "config.json").write_text(json.dumps(cfg_obj, ensure_ascii=False, indent=2), encoding="utf-8")

    shutil.copy2(DATA_DIR / "predictor_chosen.json", out_dir / "predictor_chosen.json")
    shutil.copy2(DATA_DIR / "irt_grm_params.json", out_dir / "irt_grm_params.json")
    shutil.copy2(DATA_DIR / "irt_grm_params.json", out_dir / "irt_params.json")

    export_s = round(time.perf_counter() - t0, 2)
    (DATA_DIR / "export_meta.json").write_text(
        json.dumps(
            {
                "chosen_config": exp_name,
                "chosen_spec_key": exp_rec.get("spec_key"),
                "n_features": len(base_cols),
                "export_time_s": export_s,
                "n_est_g": n_est_g,
                "n_est_b": n_est_b,
                "n_est_a": n_est_a,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"[v2/export] Đã đóng gói mô hình {exp_name!r} -> {out_dir} ({export_s:.2f}s)", flush=True)

    if mirror_artifact_dir is not None:
        _assert_safe_out_dir(mirror_artifact_dir)
        mirror_artifact_dir.mkdir(parents=True, exist_ok=True)
        for fname in (
            "calibrator.json",
            "config.json",
            "feature_scaler.json",
            "irt_grm_params.json",
            "irt_params.json",
            "lgbm_bundle.pkl",
            "predictor_chosen.json",
        ):
            shutil.copy2(out_dir / fname, mirror_artifact_dir / fname)
        print(f"[v2/export] Đã sao chép đầy đủ gói v2 sang {mirror_artifact_dir}", flush=True)

    return cfg_obj


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp-name", type=str, default=None)
    ap.add_argument("--out-dir", type=str, default=str(FINAL_DIR))
    ap.add_argument("--artifact-dir", type=str, default=str(ARTIFACT_V2_DIR))
    args = ap.parse_args()

    out_p = Path(args.out_dir)
    art_p = Path(args.artifact_dir) if args.artifact_dir else None
    train_and_export_config(args.exp_name, out_dir=out_p, mirror_artifact_dir=art_p)


if __name__ == "__main__":
    main()
