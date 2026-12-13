"""Dựng kho câu mốc `data/anchors/anchor_pool.jsonl`: mọi câu TRAIN đã có (a, b) trong IRT.

Mỗi dòng: {"id", "group", "a", "b", "subtype", "source", "grading", "language"}.
Câu test KHÔNG BAO GIỜ vào kho này (giữ 305 câu test sạch cho regression gate).
Kèm thống kê token của các model API trên từng câu (để ước tính chi phí chạy model mới): `anchor_tokens.npz`.
Chạy: python scripts/build_anchor_pool.py
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from irt_router import paths  # noqa: E402


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    irt = json.loads((paths.PREDICTOR_DIR / "irt_params.json").read_text(encoding="utf-8"))
    items = irt["items"]
    paths.ANCHORS.mkdir(parents=True, exist_ok=True)
    n, by_group = 0, Counter()
    with paths.REQUESTS.open(encoding="utf-8") as f, \
            (paths.ANCHORS / "anchor_pool.jsonl").open("w", encoding="utf-8") as out:
        for line in f:
            r = json.loads(line)
            if r["split"] != "train" or r["id"] not in items:
                continue
            it = items[r["id"]]
            row = {"id": r["id"], "group": it["group"], "a": float(it["a"]), "b": float(it["b"]),
                   "subtype": r["provenance"].get("irt_subtype"), "source": r["provenance"].get("source"),
                   "grading": r["eval"]["grading"], "language": r["meta"].get("language")}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
            by_group[it["group"]] += 1

    # token thật của các model API trên từng câu (để ước tính chi phí model mới)
    z = np.load(paths.BENCHMARK / "cell_cost_latency.npz", allow_pickle=True)
    models = [str(m) for m in z["models"]]
    api_mask = z["has_api_tokens"]
    np.savez_compressed(paths.ANCHORS / "anchor_tokens.npz", item_ids=z["item_ids"], models=np.array(models),
                        in_tok=z["in_tok_mat"], out_tok=z["out_tok_mat"], has_api_tokens=api_mask,
                        has_real_cell=z["has_real_cell"])
    print(f"Kho câu mốc: {n} câu train; theo nhóm: {dict(sorted(by_group.items()))}")
    print(f"Token API thật: {int(api_mask.sum())} ô trên {len(models)} model")


if __name__ == "__main__":
    main()
