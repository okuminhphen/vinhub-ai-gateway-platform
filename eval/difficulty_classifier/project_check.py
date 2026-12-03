"""Kiểm tra bộ phân loại (embedding + RouterBench) trên prompt thật của dự án (tiếng Việt).

Dùng kết quả đã có trong eval/results (không gọi thêm model sinh câu trả lời):
  - heldout64: cheap = openai/gpt-oss-120b (oss120), strong = gpt-5.4-mini (mini54), 64 ca.
  - clean dev: cheap = qwen3_27b hoặc gemini_flash_lite, strong = gpt54_mini (các ca có cả hai).
Nhãn cheap_ok = câu trả lời của model rẻ đạt (answer_pass). Embedding mới dùng text-embedding-3-small
(chỉ vài chục prompt tiếng Việt, chi phí không đáng kể). Dự đoán dùng kho pgvector RouterBench (train 8000).

Chạy: python -I project_check.py <repo_root> <labeled.csv> <embeddings.npy> <embedding_ids.json> <thư_mục_ra> <file_env>
"""
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from cheap_route_eval import auc, fit_logreg  # noqa: E402
from embed_prompts import embed, read_key  # noqa: E402
from pgvector_knn import psql  # noqa: E402

MODEL = "text-embedding-3-small"


def read_jsonl(p):
    return [json.loads(line) for line in Path(p).read_text(encoding="utf-8").splitlines() if line.strip()]


def load_prompts(root):
    prompts = {}
    for p in (root / "eval" / "datasets").rglob("*.jsonl"):
        for r in read_jsonl(p):
            cid = r.get("case_id") or r.get("id")
            text = r.get("prompt") or r.get("query")
            if cid and text and cid not in prompts:
                prompts[cid] = text
    return prompts


def passes(path):
    return {r["case_id"]: bool(r["answer_pass"]) for r in read_jsonl(path)
            if r.get("answer_pass") is not None and r.get("outcome", "success") == "success"}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    root, csv_path, emb_path, _ids_path, out, env = Path(sys.argv[1]), *sys.argv[2:7]
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    key = read_key(env)
    prompts = load_prompts(root)
    res_dir = root / "eval" / "results"

    sets = {}
    cheap, strong = passes(res_dir / "f05-heldout-e2e/answers_oss120.jsonl"), passes(res_dir / "f05-heldout-e2e/answers_mini54.jsonl")
    sets["heldout64 (oss120 vs mini54)"] = (cheap, strong)
    for name in ("qwen3_27b", "gemini_flash_lite"):
        c = passes(res_dir / f"f05-clean-2domain-dev/answers_{name}.jsonl")
        s = passes(res_dir / "f05-clean-2domain-dev/answers_gpt54_mini.jsonl")
        sets[f"clean_dev ({name} vs gpt54_mini)"] = (c, s)

    needed = sorted({cid for c, s in sets.values() for cid in set(c) & set(s) if cid in prompts})
    print(f"{len(needed)} prompt dự án cần embedding", flush=True)
    vecs, tokens = [], 0
    for i in range(0, len(needed), 128):
        v, u = embed([prompts[c][:8000] for c in needed[i:i + 128]], MODEL, key)
        vecs += v
        tokens += u
    xp = np.asarray(vecs, dtype=np.float64)
    xp /= np.linalg.norm(xp, axis=1, keepdims=True)
    pidx = {c: i for i, c in enumerate(needed)}

    # --- mô hình huấn luyện trên RouterBench train: logistic regression + kNN pgvector
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    xb = np.load(emb_path).astype(np.float64)
    xb /= np.linalg.norm(xb, axis=1, keepdims=True)
    tr = np.array([r["split"] == "train" for r in rows])
    # nhãn cheap_ok của RouterBench: đọc lại từ bảng pgvector (đã nạp ở bước trước)
    lab = {}
    for line in psql("p135-infra-postgres-1", "select sample_id, cheap_ok from prompt_embeddings where split='train'").strip().splitlines():
        a, b = line.split("|")
        lab[a] = int(b)
    yb = np.array([lab[r["sample_id"]] for r in rows if r["split"] == "train"])
    mu, sd = xb[tr].mean(0), xb[tr].std(0) + 1e-6
    w, b = fit_logreg((xb[tr] - mu) / sd, yb, 1.0)
    p_lr = 1 / (1 + np.exp(-(((xp - mu) / sd) @ w + b)))

    p_knn = np.zeros(len(needed))
    for i, cid in enumerate(needed):
        v = "[" + ",".join(f"{t:.6f}" for t in xp[i]) + "]"
        sql = (f"select sum(sim*cheap_ok)/sum(sim), avg(sim) from (select cheap_ok, 1-(embedding <=> '{v}'::vector) sim "
               f"from prompt_embeddings where split='train' order by embedding <=> '{v}'::vector limit 61) n")
        s, _ = psql("p135-infra-postgres-1", sql).strip().split("|")
        p_knn[i] = float(s)

    result = {"embedding_tokens": tokens, "sets": {}}
    for name, (c, s) in sets.items():
        ids = [i for i in needed if i in c and i in s]
        if len(ids) < 20:
            continue
        y = np.array([int(c[i]) for i in ids])
        sy = np.array([int(s[i]) for i in ids])
        ix = [pidx[i] for i in ids]
        entry = {"n": len(ids), "cheap_ok_rate": round(float(y.mean()), 3), "strong_ok_rate": round(float(sy.mean()), 3),
                 "strong_only_cases": int(((y == 0) & (sy == 1)).sum())}
        if 0 < y.sum() < len(y):
            entry["auc_logreg"] = round(auc(y, p_lr[ix]), 3)
            entry["auc_knn_pgvector"] = round(auc(y, p_knn[ix]), 3)
        entry["mean_p_cheap_ok"] = {"logreg": round(float(p_lr[ix].mean()), 3), "knn": round(float(p_knn[ix].mean()), 3)}
        result["sets"][name] = entry
    (out / "project_check_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
