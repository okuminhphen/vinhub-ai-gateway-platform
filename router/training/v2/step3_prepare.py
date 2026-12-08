"""Bước 3 v2 (Chuẩn bị nền):
  - Ghép 3.560 câu train gốc (data/gateway/v1/requests.jsonl) + 3.560 câu train viết lại
    (data/router/v2_rewrite/requests_rewritten.jsonl) -> 7.120 bản ghi train.
  - TUYỆT ĐỐI KHÔNG đọc/dùng 305 câu test (split='test') ở cả bản gốc lẫn bản viết lại.
  - Giữ nguyên 5 fold trong data/router/v1/folds_x.json (seed=42): bản viết lại LUÔN nằm cùng fold với câu gốc.
  - Mỗi fold k=0..4: fit IRT GRM 3 bậc (từ scripts/router/v2/fit_grm.py, cùng thiết lập với
    data/router/v2/irt_grm_params.json) chỉ trên phần train ngoài fold k -> data/router/v2/irt_folds/fold_k.json.
  - Trích xuất 31 đặc trưng v1 + C1..C4 cho 7.120 bản ghi train -> data/router/v2/features_v2.parquet.
  - Khởi tạo data/router/v2/predictor_chosen.json từ cấu hình đã chốt của v1_retrain (không chạy lại vòng chọn).
"""
from __future__ import annotations

import json
import math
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

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from transformers import AutoTokenizer  # noqa: E402

env_guard.enforce_torch_single_thread()

import fit_grm  # noqa: E402
from request_utils import (  # noqa: E402
    C1_COLS,
    C2_COLS,
    C3_COLS,
    C4_COLS,
    V1_31_COLS,
    extract_all_features_from_parsed,
    format_request_text,
    parse_request_parts,
)

env_guard.enforce_torch_single_thread()

V1_GATEWAY_DIR = ROOT / "data" / "gateway" / "v1"
V2_REWRITE_DIR = ROOT / "data" / "router" / "v2_rewrite"
V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
OUT_DIR = ROOT / "data" / "router" / "v2"
IRT_FOLDS_DIR = OUT_DIR / "irt_folds"
V1_ARTIFACT_CHOSEN = Path(r"E:\Work_Space\irt-router\artifacts\predictor\v1_retrain\predictor_chosen.json")
TOKENIZER_NAME = "intfloat/multilingual-e5-small"


def load_train_only_requests() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Đọc CHỈ các câu split=='train' từ bản gốc và bản viết lại (bỏ qua hoàn toàn split=='test')."""
    orig_train: list[dict[str, Any]] = []
    n_orig_test_skipped = 0
    for line in (V1_GATEWAY_DIR / "requests.jsonl").open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["split"] != "train":
            n_orig_test_skipped += 1
            continue
        orig_train.append(r)

    rew_train: list[dict[str, Any]] = []
    n_rew_test_skipped = 0
    for line in (V2_REWRITE_DIR / "requests_rewritten.jsonl").open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["split"] != "train":
            n_rew_test_skipped += 1
            continue
        rew_train.append(r)

    orig_train.sort(key=lambda r: r["id"])
    rew_train.sort(key=lambda r: r["id"])
    assert len(orig_train) == 3560 and n_orig_test_skipped == 305, (
        f"Sai số câu gốc: train={len(orig_train)}, test_skipped={n_orig_test_skipped}"
    )
    assert len(rew_train) == 3560 and n_rew_test_skipped == 305, (
        f"Sai số câu viết lại: train={len(rew_train)}, test_skipped={n_rew_test_skipped}"
    )
    for ro, rw in zip(orig_train, rew_train):
        assert ro["id"] == rw["id"], f"Lệch id: {ro['id']} vs {rw['id']}"
        assert ro["split"] == "train" and rw["split"] == "train"
        assert ro["provenance"]["irt_operation"] == rw["provenance"]["irt_operation"]
        assert str(ro["provenance"]["group_id"]) == str(rw["provenance"]["group_id"])
    return orig_train, rew_train


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    IRT_FOLDS_DIR.mkdir(parents=True, exist_ok=True)

    orig_train, rew_train = load_train_only_requests()
    base_ids = [r["id"] for r in orig_train]
    rew_ids = [f"{it}__rew" for it in base_ids]
    all_train_ids = base_ids + rew_ids
    assert len(all_train_ids) == 7120 and len(set(all_train_ids)) == 7120

    (OUT_DIR / "ids.json").write_text(json.dumps(all_train_ids, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "base_train_ids.json").write_text(json.dumps(base_ids, ensure_ascii=False, indent=1), encoding="utf-8")

    # 1. Áp đúng 5-fold từ folds_x.json (seed=42); bản viết lại LUÔN cùng fold với bản gốc
    fx = json.loads((V1_ROUTER_DIR / "folds_x.json").read_text(encoding="utf-8"))
    fold_of_base: dict[str, int] = {it: int(k) for it, k in fx["fold_of_x"].items()}
    for rd in fx["rounds"]:
        for it in rd["y_excluded"]:
            assert it not in fold_of_base
            fold_of_base[it] = int(rd["fold"])

    fold_base_arr = np.array([fold_of_base.get(it, -1) for it in base_ids], dtype=np.int64)
    gids_base = np.array([str(r["provenance"]["group_id"]) for r in orig_train], dtype=object)

    # Kiểm chứng 0 rò group_id và 0 tách cặp (gốc, viết lại)
    folds_base_dict = {it: int(fk) for it, fk in zip(base_ids, fold_base_arr.tolist())}
    folds_all_dict: dict[str, int] = {}
    for it, fk in folds_base_dict.items():
        folds_all_dict[it] = fk
        folds_all_dict[f"{it}__rew"] = fk

    for k in range(5):
        held_g = {g for g, fk in zip(gids_base.tolist(), fold_base_arr.tolist()) if fk == k}
        tr_g = {g for g, fk in zip(gids_base.tolist(), fold_base_arr.tolist()) if fk != k}
        assert not (held_g & tr_g), f"Rò group_id ở lượt {k}: {list(held_g & tr_g)[:5]}"
        for it in base_ids:
            assert folds_all_dict[it] == folds_all_dict[f"{it}__rew"], f"Lệch fold cặp gốc/viết lại: {it}"

    (OUT_DIR / "folds_base.json").write_text(json.dumps(folds_base_dict, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT_DIR / "folds.json").write_text(json.dumps(folds_all_dict, ensure_ascii=False, indent=1), encoding="utf-8")
    print(
        f"[v2/step3_prepare] Đã gán 5-fold cho {len(base_ids)} câu gốc + {len(rew_ids)} câu viết lại = {len(all_train_ids)} bản ghi "
        f"(0 rò group_id, 0 tách cặp): { {k: int((fold_base_arr == k).sum()) * 2 for k in range(5)} }",
        flush=True,
    )

    # Copy cấu hình đã chọn từ v1_retrain sang data/router/v2/predictor_chosen.json (nếu chưa có)
    chosen_src = V1_ARTIFACT_CHOSEN if V1_ARTIFACT_CHOSEN.exists() else (V1_ROUTER_DIR / "predictor_chosen.json")
    chosen_obj = json.loads(chosen_src.read_text(encoding="utf-8"))
    (OUT_DIR / "predictor_chosen.json").write_text(
        json.dumps(chosen_obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 2. Fit IRT GRM 3 bậc chống rò cho từng fold k=0..4 (không dùng data/router/v1/irt_params.json)
    grm_full = json.loads((OUT_DIR / "irt_grm_params.json").read_text(encoding="utf-8"))
    assert grm_full["model_type"] == "grm_shared_grading_thresholds" and int(grm_full["n_buckets"]) == 3
    a_mode = str(grm_full.get("a_mode", "item"))

    ds = fit_grm.load_v2_train_data()
    real_cells = ds["real_grm_cells_train"]
    item_grp = ds["item_group_train"]
    item_grd = ds["item_grading_train"]
    item_sub = ds["item_subtype_train"]

    for k in range(5):
        fold_p = IRT_FOLDS_DIR / f"fold_{k}.json"
        tf0 = time.perf_counter()
        holdout_ids = {it for it, fk in folds_base_dict.items() if fk == k}
        tr_real = [c for c in real_cells if c[0] not in holdout_ids]
        tr_imp = fit_grm.build_imputed_grm_from_observed_real(tr_real, item_grp, item_grd)
        tr_cells = sorted(tr_real + tr_imp, key=lambda x: (x[0], x[3]))
        fk_fit = fit_grm.fit_grm(
            tr_cells,
            a_mode=a_mode,
            item_subtype=item_sub if a_mode == "subtype" else None,
        )
        obj = fk_fit.to_json()
        for it_id, info in obj["items"].items():
            info["log_a"] = float(math.log(max(float(info["a"]), 1e-12)))
        obj["fold"] = k
        obj["n_train_items"] = len(fk_fit.items)
        obj["n_holdout_items"] = len(holdout_ids)
        obj["n_train_real_cells"] = len(tr_real)
        obj["n_train_imputed_cells"] = len(tr_imp)
        fold_p.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")

        # Kiểm tương quan với irt_grm_params.json trên các câu train của fold
        common_its = sorted(obj["items"].keys())
        b_fk = np.array([obj["items"][i]["b"] for i in common_its])
        b_fl = np.array([grm_full["items"][i]["b"] for i in common_its])
        r_b = float(np.corrcoef(b_fk, b_fl)[0, 1])
        print(
            f"  [grm_fold {k}] {len(fk_fit.items)} câu ({len(tr_real)} thật + {len(tr_imp)} điền) "
            f"trong {time.perf_counter()-tf0:.2f}s | r(b_fold, b_grm_full)={r_b:.6f}",
            flush=True,
        )

    # 3. Trích xuất 31 đặc trưng v1 + C1..C4 cho 7.120 bản ghi train (3.560 gốc + 3.560 viết lại)
    tf_feat0 = time.perf_counter()
    print(f"[v2/step3_prepare] Nạp tokenizer {TOKENIZER_NAME} (local cache) để đếm token...", flush=True)
    try:
        tok = AutoTokenizer.from_pretrained(TOKENIZER_NAME, local_files_only=True)
    except Exception:
        tok = AutoTokenizer.from_pretrained(TOKENIZER_NAME)
    tok.model_max_length = 10**9

    combined_reqs = orig_train + rew_train
    parsed_list = [parse_request_parts(r) for r in combined_reqs]
    req_texts = [
        format_request_text(p["full_question"], p["tools"], p["choices"], prefix="query: ")
        for p in parsed_list
    ]
    q_texts = [p["full_question"] for p in parsed_list]

    n_tok_full: list[int] = []
    n_tok_q: list[int] = []
    bs = 256
    for i in range(0, len(combined_reqs), bs):
        ef = tok(req_texts[i : i + bs], truncation=False, padding=False, add_special_tokens=True)
        eq = tok(q_texts[i : i + bs], truncation=False, padding=False, add_special_tokens=True)
        n_tok_full.extend(len(x) for x in ef["input_ids"])
        n_tok_q.extend(len(x) for x in eq["input_ids"])

    expected_cols = V1_31_COLS + C1_COLS + C2_COLS + C3_COLS + C4_COLS
    feat_rows: list[dict[str, Any]] = []
    for i, row_id in enumerate(all_train_ids):
        fdict = extract_all_features_from_parsed(parsed_list[i], n_tok_full[i], n_tok_q[i])
        row_out: dict[str, Any] = {
            "id": row_id,
            "base_id": base_ids[i] if i < 3560 else base_ids[i - 3560],
            "is_rewritten": 0 if i < 3560 else 1,
        }
        for c in expected_cols:
            row_out[c] = float(fdict[c])
        feat_rows.append(row_out)

    df = pd.DataFrame(feat_rows)
    assert len(df) == 7120
    for c in expected_cols:
        arr = df[c].to_numpy(dtype=np.float64)
        assert not np.isnan(arr).any() and not np.isinf(arr).any(), f"NaN/Inf ở cột {c}"

    # Đối chiếu parity đặc trưng trên 3.560 câu gốc với features_v1.parquet (nếu có)
    v1_pq = V1_ROUTER_DIR / "features_v1.parquet"
    if v1_pq.exists():
        df_v1 = pd.read_parquet(v1_pq).set_index("id").loc[base_ids]
        max_diff = float(np.max(np.abs(df.iloc[:3560][expected_cols].to_numpy() - df_v1[expected_cols].to_numpy())))
        assert max_diff < 1e-6, f"Đặc trưng bản gốc lệch so với v1: max_diff={max_diff}"
        print(f"[v2/step3_prepare] Kiểm parity 3.560 câu gốc vs features_v1.parquet: max_diff={max_diff:.2e}", flush=True)

    pq_path = OUT_DIR / "features_v2.parquet"
    df.to_parquet(pq_path, index=False)
    total_s = time.perf_counter() - t0
    feat_s = time.perf_counter() - tf_feat0
    prep_meta = {
        "n_orig_train": 3560,
        "n_rew_train": 3560,
        "n_total_train_rows": 7120,
        "n_test_touched": 0,
        "feature_extract_time_s": round(feat_s, 2),
        "total_prepare_time_s": round(total_s, 2),
    }
    (OUT_DIR / "prepare_meta.json").write_text(json.dumps(prep_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[v2/step3_prepare] Đã lưu {pq_path} ({len(df)} dòng, {len(expected_cols)} đặc trưng) trong {total_s:.1f}s",
        flush=True,
    )


if __name__ == "__main__":
    main()
