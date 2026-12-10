"""V3 bước 3: train bộ đoán (nhóm, b, log a, σ_b) trên bộ viết lại, OOF 5 fold + gói cuối.

Giữ cấu hình C1 của v2: e5-small B1 → PCA-64, nối 45 đặc trưng (bỏ đặc trưng hình thức và c3_*),
xóa ngẫu nhiên 20% metadata (c4_*) ở hàng train, LightGBM 3 đầu với early stopping trong fold con.
Khác v2:
  - Một bộ dữ liệu: bản viết lại 3.561 câu train (không còn 7.120 dòng gốc + viết lại).
  - Nhãn a, b, θ từ IRT 2PL đạt/trượt (artifacts/predictor/v3/irt_params.json; fold: data/v3/irt_folds).
  - Thêm 2 LightGBM quantile (10%, 90%) cho b: σ_b = (q90 − q10) / 2,563 × s, s chọn trên OOF.
  - P = Σ_g p(g) · σ(a(θ − b) / √(1 + π a² σ_b² / 8)); bảng isotonic vẫn được fit để so sánh (tùy chọn).

Đầu ra:
  data/v3/oof.npz                       OOF trên câu có fold ≥ 0: p_group, b, log_a, q10, q90 (có / không metadata)
  artifacts/predictor/v3/               config.json, feature_scaler.json, lgbm_bundle.pkl, calibrator.json, irt_params.json
Chạy: python scripts/v3/train_predictor.py
"""
from __future__ import annotations

import datetime as dt
import json
import math
import pickle
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import numpy as np  # noqa: E402
import scipy.special  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.isotonic import IsotonicRegression  # noqa: E402
from sklearn.model_selection import StratifiedGroupKFold  # noqa: E402

from irt_router.features.request import C4_COLS, transform_feature_matrix  # noqa: E402

import lightgbm as lgb  # noqa: E402

D = ROOT / "data" / "v3"
ART = ROOT / "artifacts" / "predictor" / "v3"
V2 = ROOT / "artifacts" / "predictor" / "v3"  # cột đặc trưng và cấu hình embedding (giữ như gói hiện tại)
GROUPS = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]
Z90 = 2.5631  # q90 − q10 của phân phối chuẩn, tính theo đơn vị độ lệch chuẩn
DROP = 0.2
LGB = dict(learning_rate=0.05, num_leaves=31, min_child_samples=20, subsample=0.8, subsample_freq=1,
           colsample_bytree=0.8, n_jobs=4, verbose=-1)


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def blank_c4(f: np.ndarray, cols: list[str], prob: float, seed: int) -> np.ndarray:
    out = f.copy()
    idx = [j for j, c in enumerate(cols) if c in C4_COLS]
    mask = np.ones(len(out), bool) if prob >= 1 else (np.random.default_rng(seed).random(len(out)) < prob)
    for j in idx:
        out[mask, j] = 1.0 if cols[j] in ("c4_dom_chung", "c4_uc_khong_ro") else 0.0
    return out


def p_sigma(pg, a, b, theta, sig=None):
    """pg [n,G], a,b [n], theta [n,M,G] hoặc [M,G], sig [n] hoặc None → P [n,M]."""
    if theta.ndim == 2:
        theta = np.broadcast_to(theta, (len(b),) + theta.shape)
    z = a[:, None, None] * (theta - b[:, None, None])
    if sig is not None:
        z = z / np.sqrt(1.0 + math.pi * (a * sig)[:, None, None] ** 2 / 8.0)
    return np.einsum("ig,img->im", pg, scipy.special.expit(z))


def theta_mat(params: dict, models: list[str]) -> np.ndarray:
    return np.array([[params["theta"][m][g] for g in GROUPS] for m in models], dtype=np.float64)


def fit_heads(X, yg, b, la, Xva=None, ygva=None, bva=None, lava=None, n_est=None, seed=42):
    """Có Xva: early stopping, trả về số cây. Không có: train với n_est cho sẵn."""
    out = {}
    specs = [
        ("clf_g", lgb.LGBMClassifier, dict(objective="multiclass", num_class=6), yg, ygva, 400, seed),
        ("reg_b", lgb.LGBMRegressor, dict(), b, bva, 400, seed + 100),
        ("reg_a", lgb.LGBMRegressor, dict(), la, lava, 400, seed + 200),
        ("q10", lgb.LGBMRegressor, dict(objective="quantile", alpha=0.1), b, bva, 400, seed + 300),
        ("q90", lgb.LGBMRegressor, dict(objective="quantile", alpha=0.9), b, bva, 400, seed + 400),
    ]
    for name, cls, extra, y, yva, cap, sd in specs:
        if Xva is not None:
            m = cls(n_estimators=cap, random_state=sd, **extra, **LGB)
            m.fit(X, y, eval_set=[(Xva, yva)], callbacks=[lgb.early_stopping(25, verbose=False)])
            out[name] = max(int(m.best_iteration_ or 60), 15)
        else:
            m = cls(n_estimators=int(n_est[name]), random_state=sd, **extra, **LGB)
            m.fit(X, y)
            out[name] = m
    return out


def predict_heads(h, X):
    q10, q90 = h["q10"].predict(X), h["q90"].predict(X)
    return {"pg": h["clf_g"].predict_proba(X), "b": h["reg_b"].predict(X),
            "la": np.clip(h["reg_a"].predict(X), -2.5, 2.5), "q10": np.minimum(q10, q90), "q90": np.maximum(q10, q90)}


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t_all = time.time()
    full = load_json(ART / "irt_params.json")
    models = list(full["models"])
    folds = load_json(D / "folds.json")
    req = {json.loads(x)["id"]: json.loads(x) for x in (ROOT / "data" / "benchmark" / "requests.jsonl")
           .read_text(encoding="utf-8").splitlines() if x.strip()}
    ids = sorted(full["items"])  # 3.561 câu train
    assert len(ids) == 3561 and set(ids) == set(folds)
    fold = np.array([folds[i] for i in ids])
    yg = np.array([GROUPS.index(full["items"][i]["group"]) for i in ids])
    gid = np.array([str(req[i]["provenance"].get("group_id") or i) for i in ids])

    cols = list(load_json(V2 / "feature_scaler.json")["base_feature_cols"])
    fz = np.load(D / "feat_rw.npz")
    fzn = np.load(D / "feat_rw_nometa.npz")
    fcols = [str(c) for c in fz["cols"]]
    pos = {str(x): k for k, x in enumerate(fz["ids"])}
    rows = np.array([pos[i] for i in ids])
    sel = [fcols.index(c) for c in cols]
    F = transform_feature_matrix(fz["X"][rows][:, sel], cols)
    Fn = transform_feature_matrix(fzn["X"][rows][:, sel], cols)
    eids = load_json(D / "emb_rw.ids.json")
    epos = {x: k for k, x in enumerate(eids)}
    E = np.load(D / "emb_rw.npy")[np.array([epos[i] for i in ids])]

    n = len(ids)
    res = {k: np.full((n, 6) if k.startswith("pg") else n, np.nan) for k in
           ["pg", "b", "la", "q10", "q90", "pg_nm", "b_nm", "la_nm", "q10_nm", "q90_nm"]}
    theta_oof = np.full((n, len(models), 6), np.nan)
    hps = []
    for k in range(5):
        t0 = time.time()
        fk = load_json(D / "irt_folds" / f"fold_{k}.json")
        tr = np.where(fold != k)[0]
        va = np.where(fold == k)[0]
        b_tr = np.array([fk["items"][ids[i]]["b"] for i in tr])
        la_tr = np.log(np.array([fk["items"][ids[i]]["a"] for i in tr]))
        sgkf = StratifiedGroupKFold(n_splits=10, shuffle=True, random_state=42 + k)
        itr, iva = next(sgkf.split(np.zeros(len(tr)), yg[tr], gid[tr]))
        pca = PCA(n_components=64, random_state=42).fit(E[tr])
        Xtr = np.hstack([pca.transform(E[tr]), blank_c4(F[tr], cols, DROP, 42 + k)]).astype(np.float32)
        hp = fit_heads(Xtr[itr], yg[tr][itr], b_tr[itr], la_tr[itr], Xtr[iva], yg[tr][iva], b_tr[iva], la_tr[iva])
        hps.append(hp)
        h = fit_heads(Xtr, yg[tr], b_tr, la_tr, n_est=hp, seed=42)
        for suf, FF in (("", F), ("_nm", Fn)):
            pr = predict_heads(h, np.hstack([pca.transform(E[va]), FF[va]]).astype(np.float32))
            res["pg" + suf][va] = pr["pg"]
            for key in ("b", "la", "q10", "q90"):
                res[key + suf][va] = pr[key]
        theta_oof[va] = theta_mat(fk, models)
        print(f"fold {k}: train {len(tr)}, OOF {len(va)}, cây {hp}, {time.time() - t0:.0f}s", flush=True)

    oof_rows = np.where(fold >= 0)[0]
    b_true = np.array([full["items"][i]["b"] for i in ids])
    np.savez(D / "oof.npz", ids=np.array(ids), fold=fold, oof_rows=oof_rows, theta_oof=theta_oof, b_true=b_true,
             models=np.array(models), **res)

    # --- Y, ô thật (để chọn hệ số s của σ_b và fit isotonic trên OOF)
    z = np.load(ROOT / "data" / "benchmark" / "cell_cost_latency.npz", allow_pickle=True)
    zpos = {str(x): k for k, x in enumerate(z["item_ids"])}
    zm = [str(x) for x in z["models"]]
    zr = np.array([zpos[i] for i in ids])
    zc = np.array([zm.index(m) for m in models])
    Y = z["pass_mat"][zr][:, zc]
    real = z["has_real_cell"][zr][:, zc].astype(bool)

    a_oof = np.exp(res["la"])
    sig_raw = (res["q90"] - res["q10"]) / Z90
    grid = np.round(np.arange(0.0, 3.01, 0.1), 2)
    scores: dict[float, float] = {}
    Ysub, rsub = Y[oof_rows], real[oof_rows]

    def nll_sub(P):
        p = np.clip(P, 1e-6, 1 - 1e-6)
        return float(-(Ysub * np.log(p) + (1 - Ysub) * np.log(1 - p))[rsub].mean())

    for s in grid:
        scores[float(s)] = nll_sub(p_sigma(res["pg"][oof_rows], a_oof[oof_rows], res["b"][oof_rows],
                                           theta_oof[oof_rows], s * sig_raw[oof_rows]))
    s_best = min(scores, key=scores.get)
    print("log-loss ô theo hệ số s của σ_b:", {k: round(v, 4) for k, v in scores.items() if k in (0.0, 0.5, 1.0, 1.5, 2.0, s_best)},
          "→ chọn s =", s_best, flush=True)

    # --- gói cuối trên toàn bộ 3.561 câu, nhãn từ fit đầy đủ
    n_est = {k: int(round(statistics.median([h[k] for h in hps]))) for k in hps[0]}
    b_all = np.array([full["items"][i]["b"] for i in ids])
    la_all = np.log(np.array([full["items"][i]["a"] for i in ids]))
    pca = PCA(n_components=64, random_state=42).fit(E)
    X = np.hstack([pca.transform(E), blank_c4(F, cols, DROP, 42)]).astype(np.float32)
    h = fit_heads(X, yg, b_all, la_all, n_est=n_est, seed=42)
    with (ART / "lgbm_bundle.pkl").open("wb") as fp:
        pickle.dump({"pca": pca, "clf_g": h["clf_g"], "reg_b": h["reg_b"], "reg_a": h["reg_a"],
                     "reg_b_q10": h["q10"], "reg_b_q90": h["q90"]}, fp)

    P_raw = p_sigma(res["pg"][oof_rows], a_oof[oof_rows], res["b"][oof_rows], theta_oof[oof_rows])
    iso = IsotonicRegression(y_min=1e-4, y_max=1 - 1e-4, out_of_bounds="clip").fit(
        np.clip(P_raw[rsub], 1e-6, 1 - 1e-6), Ysub[rsub])
    (ART / "calibrator.json").write_text(json.dumps({"method": "isotonic", "x_thresholds": [float(x) for x in iso.X_thresholds_],
                                                      "y_thresholds": [float(y) for y in iso.y_thresholds_],
                                                      "note": "Chỉ dùng khi config.uncertainty = 'isotonic' (để so sánh)"},
                                                     ensure_ascii=False, indent=1), encoding="utf-8")
    f64 = F.astype(np.float64)
    sd = f64.std(0)
    (ART / "feature_scaler.json").write_text(json.dumps({
        "feature_cols": cols, "base_feature_cols": cols, "feat_groups": [],
        "log1p_cols": load_json(V2 / "feature_scaler.json").get("log1p_cols", []),
        "mean": [float(x) for x in f64.mean(0)], "std": [float(x) if x > 1e-6 else 1.0 for x in sd]},
        ensure_ascii=False, indent=1), encoding="utf-8")
    cfg2 = load_json(V2 / "config.json")
    cfg = {
        "version": "v3", "created_at": dt.datetime.now().astimezone().isoformat(),
        "description": "Bộ viết lại 3.561 câu train; IRT 2PL đạt/trượt; C1 (45 đặc trưng, xóa 20% c4); σ_b quantile",
        "embedding": cfg2["embedding"],
        "architecture": {"head_type": "lightgbm_pca64", "pca_dim": 64, "n_features": len(cols),
                         "n_est": n_est, "c4_metadata_dropout_train": DROP},
        "uncertainty": "sigma_b", "sigma_b": {"method": "quantile_q10_q90", "z_span": Z90, "scale": s_best,
                                              "oof_logloss_by_scale": scores},
        "calibration_method": "none (σ_b); isotonic tùy chọn trong calibrator.json",
        "irt_source": "artifacts/predictor/v3/irt_params.json",
        "n_train_items": n, "groups": GROUPS, "models": models,
        "order_cheap_to_expensive": cfg2["order_cheap_to_expensive"],
        "theta": full["theta"],
    }
    (ART / "config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Đã ghi gói {ART} (cây {n_est}), tổng {time.time() - t_all:.0f}s", flush=True)


if __name__ == "__main__":
    main()
