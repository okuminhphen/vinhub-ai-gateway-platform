"""Nạp embedding vào pgvector (database riêng) và thử phân loại bằng kNN.

Chạy: python -I pgvector_knn.py <labeled.csv> <embeddings.npy> <embedding_ids.json> <thư_mục_ra> [container]
Dùng `docker exec psql` nên không cần driver Python. Database `routerbench_difficulty`
được tạo riêng, không đụng dữ liệu của ứng dụng. Chỉ train (8000) được nạp làm kho tra cứu;
val/test là truy vấn.
"""
import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

DB = "routerbench_difficulty"
LABELS = ["easy", "medium", "hard"]


def psql(container, sql, db=DB, stdin=None):
    cmd = ["docker", "exec", "-i", container, "sh", "-c",
           f'psql -U "$POSTGRES_USER" -d {db} -v ON_ERROR_STOP=1 -At']
    r = subprocess.run(cmd, input=(stdin or sql), capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        raise SystemExit(r.stderr[-800:])
    return r.stdout


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    csv_path, emb_path, ids_path, out = sys.argv[1:5]
    ct = sys.argv[5] if len(sys.argv) > 5 else "p135-infra-postgres-1"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert json.loads(Path(ids_path).read_text(encoding="utf-8")) == [r["sample_id"] for r in rows]
    x = np.load(emb_path).astype(np.float32)
    x /= np.linalg.norm(x, axis=1, keepdims=True)

    exists = psql(ct, f"select 1 from pg_database where datname='{DB}'", db="postgres").strip()
    if not exists:
        psql(ct, f"create database {DB}", db="postgres")
    psql(ct, """
        create extension if not exists vector;
        drop table if exists prompt_embeddings;
        create table prompt_embeddings (
          sample_id text primary key, split text not null, difficulty text not null,
          eval_name text not null, embedding vector(1536) not null);""")

    # nạp bằng COPY (từ stdin), dạng '[v1,v2,...]'
    lines = ["\t".join([r["sample_id"], r["split"], r["difficulty"], r["eval_name"],
                        "[" + ",".join(f"{v:.6f}" for v in x[i]) + "]"]) for i, r in enumerate(rows)]
    psql(ct, "", stdin="copy prompt_embeddings from stdin;\n" + "\n".join(lines) + "\n\\.\n")
    print(psql(ct, "select split, count(*) from prompt_embeddings group by 1 order by 1"))
    psql(ct, "create index if not exists prompt_embeddings_hnsw on prompt_embeddings "
             "using hnsw (embedding vector_cosine_ops) where split='train'; analyze prompt_embeddings;")

    # kNN: với mỗi truy vấn val/test, lấy k láng giềng gần nhất trong tập train, bỏ phiếu theo độ tương đồng
    def knn_eval(split, k):
        sql = f"""
        select q.sample_id, q.difficulty, n.difficulty, 1 - (n.embedding <=> q.embedding)
        from prompt_embeddings q
        cross join lateral (
          select t.difficulty, t.embedding from prompt_embeddings t
          where t.split='train' order by t.embedding <=> q.embedding limit {k}) n
        where q.split='{split}'"""
        res = psql(ct, sql.replace("\n", " ")).strip().splitlines()
        votes = {}
        truth = {}
        for line in res:
            sid, true, nb, sim = line.split("|")
            truth[sid] = true
            votes.setdefault(sid, {lab: 0.0 for lab in LABELS})[nb] += float(sim)
        pred = {s: max(v, key=v.get) for s, v in votes.items()}
        acc = float(np.mean([pred[s] == truth[s] for s in truth]))
        f1 = []
        for c in LABELS:
            tp = sum(pred[s] == c and truth[s] == c for s in truth)
            fp = sum(pred[s] == c and truth[s] != c for s in truth)
            fn = sum(pred[s] != c and truth[s] == c for s in truth)
            f1.append(2 * tp / max(1, 2 * tp + fp + fn))
        return acc, float(np.mean(f1))

    result = {"val": {}}
    best_k, best_f1 = None, -1
    for k in (5, 15, 31, 61):
        acc, f1 = knn_eval("val", k)
        result["val"][k] = {"acc": round(acc, 4), "macro_f1": round(f1, 4)}
        print(f"k={k}: val acc={acc:.4f} macro-F1={f1:.4f}", flush=True)
        if f1 > best_f1:
            best_k, best_f1 = k, f1
    acc, f1 = knn_eval("test", best_k)
    result["best_k"] = best_k
    result["test"] = {"acc": round(acc, 4), "macro_f1": round(f1, 4)}
    print("test", result["test"])
    (out / "pgvector_knn_result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
