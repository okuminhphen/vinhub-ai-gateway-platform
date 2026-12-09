"""V3 bước 2: fold và fit IRT 2PL theo fold (nhãn OOF chống rò).

Fold: giữ nguyên fold của v1/v2 (data/v2_train/folds_base.json, 5 fold 0..4; -1 = luôn nằm trong phần train).
Câu mới chuyển từ test sang train (suyluan_0610) được gán vào fold có ít câu nhất.

Fit fold k: cùng cách fit với scripts/fit_irt.py nhưng bỏ mọi câu thuộc fold k.
Đầu ra: data/v3/folds.json, data/v3/irt_folds/fold_k.json
Chạy: python scripts/v3/fit_irt_folds.py
"""
from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))
import fit_irt as F  # noqa: E402
from irt_router.core import irt  # noqa: E402

OUT = ROOT / "data" / "v3"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ds = F.load_cells()
    base = json.loads((ROOT / "data" / "v2_train" / "folds_base.json").read_text(encoding="utf-8"))
    folds = {}
    for it in ds["train_ids"]:
        if it in base:
            folds[it] = int(base[it])
    new = [it for it in ds["train_ids"] if it not in base]
    for it in new:
        cnt = Counter(v for v in folds.values() if v >= 0)
        folds[it] = min(range(5), key=lambda k: (cnt[k], k))
        print(f"gán {it} -> fold {folds[it]}")
    assert len(folds) == len(ds["train_ids"])
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "folds.json").write_text(json.dumps(folds, ensure_ascii=False, indent=0), encoding="utf-8")

    cells = ds["real"] + ds["imputed"]
    (OUT / "irt_folds").mkdir(exist_ok=True)
    for k in range(5):
        t0 = time.time()
        sub = [c for c in cells if folds[c[0]] != k]
        fit = irt.fit_irt(sub)
        p = fit.to_json()
        p.update({"fold": k, "n_items": len(fit.items), "model": "2PL đạt/trượt, a theo câu"})
        (OUT / "irt_folds" / f"fold_{k}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        print(f"fold {k}: {len(fit.items)} câu, {len(sub)} ô, {time.time() - t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
