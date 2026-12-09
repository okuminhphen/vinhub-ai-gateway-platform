"""Lượt đầy đủ, phía router local (IRT v2): đoán P cho từng câu, ghi lựa chọn ở các ngưỡng τ.

Chạy với cwd = router/ của worktree, bằng python của venv irt-router-v2:
  python irt_run.py --requests data/test/requests.jsonl --out <...>/irt_goc.jsonl
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

from irt_router.core.selection import select_cheapest_above_tau  # noqa: E402
from irt_router.service.app import RouterService, load_service_config  # noqa: E402

HERE = Path(__file__).resolve().parent
TAUS = [0.50, 0.60, 0.70, 0.80, 0.85, 0.90, 0.95, 0.98]

ap = argparse.ArgumentParser()
ap.add_argument("--requests", required=True, type=Path)
ap.add_argument("--out", required=True, type=Path)
ap.add_argument("--ids-file", type=Path, default=HERE / "all_ids.json")
a = ap.parse_args()

ids = json.loads(a.ids_file.read_text(encoding="utf-8"))["ids"]
reqs = {}
for line in a.requests.open(encoding="utf-8"):
    r = json.loads(line)
    reqs[r["id"]] = r["request"]

rt = RouterService(load_service_config()).runtime
order = list(rt.order_cheap)
rt.predict(dict(reqs[ids[0]]))          # làm nóng, không tính vào độ trễ
t_all = time.perf_counter()
with a.out.open("w", encoding="utf-8") as f:
    for it in ids:
        req = dict(reqs[it])
        t0 = time.perf_counter()
        pred = rt.predict(req)
        ms = (time.perf_counter() - t0) * 1000
        P = pred["P"]
        f.write(json.dumps({"id": it, "group_pred": pred["predicted_group"], "a": pred["a"], "b": pred["b"],
                            "router_latency_ms": round(ms, 2), "P": P,
                            "choice": {f"{t:.2f}": select_cheapest_above_tau(order, P, t)[0] for t in TAUS}},
                           ensure_ascii=False) + "\n")
print(f"{a.out.name}: {len(ids)} câu trong {time.perf_counter() - t_all:.0f}s")
