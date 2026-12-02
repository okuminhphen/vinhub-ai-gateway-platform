"""Độ tương đồng top-1 tới kho dev của dự án: prompt cùng miền (held-out) so với lạ miền (RouterBench).

Dùng để đặt ngưỡng "đủ gần" cho thiết kế: không đủ láng giềng gần thì dùng classifier hiện tại.
Cần bảng project_prompts (do indomain_eval.py tạo) trong pgvector.

Chạy: python -m eval.difficulty_classifier.ood_similarity <thư_mục_nhãn> <routerbench_labeled.csv> <routerbench_embeddings.npy> <thư_mục_ra>
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

from eval.difficulty_classifier.pgvector_knn import psql

CT = "p135-infra-postgres-1"


def top1(vec):
    v = "[" + ",".join(f"{t:.6f}" for t in vec) + "]"
    out = psql(CT, f"select 1-(embedding <=> '{v}'::vector) from project_prompts where dev order by embedding <=> '{v}'::vector limit 1")
    return float(out.strip())


def summary(a):
    a = np.asarray(a)
    return {"n": len(a), "mean": round(float(a.mean()), 3), "p05": round(float(np.percentile(a, 5)), 3),
            "p50": round(float(np.percentile(a, 50)), 3), "p95": round(float(np.percentile(a, 95)), 3)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    rb_csv, rb_emb, out = sys.argv[2], sys.argv[3], Path(sys.argv[4])  # argv[1] (thư mục nhãn) không dùng
    out.mkdir(parents=True, exist_ok=True)
    # held-out của dự án: lấy vector đã nạp trong pgvector, bỏ lineage để không tự khớp chính mình
    rows = psql(CT, "select case_id, lineage, embedding::text from project_prompts where not dev").strip().splitlines()
    held = []
    for line in rows:
        _, lineage, emb = line.split("|", 2)
        vec = np.array(json.loads(emb))
        v = "[" + ",".join(f"{t:.6f}" for t in vec) + "]"
        held.append(float(psql(CT, f"select 1-(embedding <=> '{v}'::vector) from project_prompts where dev and lineage <> '{lineage}' "
                                   f"order by embedding <=> '{v}'::vector limit 1").strip()))
    with open(rb_csv, encoding="utf-8", newline="") as fh:
        split = [r["split"] for r in csv.DictReader(fh)]
    x = np.load(rb_emb)
    idx = [i for i, s in enumerate(split) if s == "test"][:300]
    rb = [top1(x[i] / np.linalg.norm(x[i])) for i in idx]
    res = {"heldout_project_top1_similarity": summary(held), "routerbench_top1_similarity": summary(rb)}
    lo = res["routerbench_top1_similarity"]["p95"]
    hi = res["heldout_project_top1_similarity"]["p05"]
    res["note"] = f"RouterBench p95={lo}, project held-out p05={hi}: ngưỡng 'đủ gần' đặt trong khoảng này nếu hai nhóm tách được"
    res["share_above"] = {str(t): {"project_heldout": round(float(np.mean(np.array(held) >= t)), 3),
                                   "routerbench": round(float(np.mean(np.array(rb) >= t)), 3)}
                          for t in (0.4, 0.5, 0.55, 0.6, 0.65, 0.7)}
    (out / "ood_similarity.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
