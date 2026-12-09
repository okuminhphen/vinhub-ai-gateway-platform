"""Lượt thử 96 câu: rút mẫu cố định (16 câu × 6 nhóm) rồi cho router local (IRT v2) chọn model.

Chạy từ thư mục router/ của worktree, bằng python của venv irt-router-v2.
Ghi: sample_ids.json (danh sách khóa), irt_choices.jsonl (mỗi câu một dòng).
"""
import hashlib
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.stdout.reconfigure(encoding="utf-8")

from irt_router.core.selection import select_cheapest_above_tau  # noqa: E402
from irt_router.service.app import RouterService, load_service_config  # noqa: E402

OUT = Path(__file__).resolve().parent
SEED = 20261209
PER_GROUP = 16
TAUS = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98]

z = np.load("data/test/cell_cost_latency.npz", allow_pickle=True)
ids = [str(x) for x in z["item_ids"]]
groups = [str(x) for x in z["groups"]]
real = z["has_real_cell"].astype(bool)

by_group = defaultdict(list)
for i, (it, g) in enumerate(zip(ids, groups)):
    if real[i].all():            # chỉ lấy câu có đủ ô thật của cả 12 model
        by_group[g].append(it)

rng = random.Random(SEED)
sample = []
for g in sorted(by_group):
    pool = sorted(by_group[g])
    sample += rng.sample(pool, PER_GROUP)
sample_file = OUT / "sample_ids.json"
payload = {"seed": SEED, "per_group": PER_GROUP, "source": "router/data/test/requests.jsonl (câu gốc)",
           "pool_sizes": {g: len(v) for g, v in sorted(by_group.items())}, "ids": sample}
sample_file.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
print("pool mỗi nhóm:", payload["pool_sizes"])
print("số câu:", len(sample), "sha256 danh sách:", hashlib.sha256("\n".join(sample).encode()).hexdigest()[:16])

reqs = {}
for line in open("data/test/requests.jsonl", encoding="utf-8"):
    r = json.loads(line)
    reqs[r["id"]] = r

rt = RouterService(load_service_config()).runtime
order = list(rt.order_cheap)
rt.predict(dict(reqs[sample[0]]["request"]))      # làm nóng, không tính vào độ trễ

with (OUT / "irt_choices.jsonl").open("w", encoding="utf-8") as f:
    for it in sample:
        req = dict(reqs[it]["request"])
        t0 = time.perf_counter()
        pred = rt.predict(req)
        ms = (time.perf_counter() - t0) * 1000
        P = pred["P"]
        row = {"id": it, "group_true": groups[ids.index(it)], "group_pred": pred["predicted_group"],
               "a": pred["a"], "b": pred["b"], "router_latency_ms": round(ms, 2), "P": P,
               "choice": {f"{t:.2f}": select_cheapest_above_tau(order, P, t)[0] for t in TAUS}}
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
print("đã ghi irt_choices.jsonl")
