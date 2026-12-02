"""Tạo embedding cho 10.000 prompt RouterBench bằng OpenAI (mặc định text-embedding-3-small).

Chạy: python -I embed_prompts.py <labeled.csv> <thư_mục_ra> <file_env> [model] [giới_hạn_dòng]
- Key đọc từ file env (dòng OPENAI_API_KEY=...), không in ra, không ghi lại.
- Lưu từng lô vào <ra>/parts/, chạy lại sẽ tiếp tục từ chỗ dừng.
- Kết quả: embeddings_<model>.npy (float32, theo thứ tự CSV) + embedding_meta.json.
"""
import csv
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np

BATCH = 128
URL = "https://api.openai.com/v1/embeddings"


def read_key(env_path):
    for line in Path(env_path).read_text(encoding="utf-8").splitlines():
        if line.startswith("OPENAI_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("Không thấy OPENAI_API_KEY trong file env")


def embed(texts, model, key):
    body = json.dumps({"model": model, "input": texts}).encode()
    for attempt in range(6):
        req = urllib.request.Request(URL, body, {
            "Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.load(r)
            items = sorted(data["data"], key=lambda d: d["index"])
            return [d["embedding"] for d in items], data["usage"]["total_tokens"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503) and attempt < 5:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"OpenAI trả HTTP {e.code} (dừng, không in chi tiết)")
        except urllib.error.URLError:
            time.sleep(2 ** attempt)
    raise SystemExit("Hết lượt thử")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    csv_path, out, env = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    model = sys.argv[4] if len(sys.argv) > 4 else "text-embedding-3-small"
    limit = int(sys.argv[5]) if len(sys.argv) > 5 else None
    key = read_key(env)
    with open(csv_path, encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if limit:
        rows = rows[:limit]
    parts = out / "parts"
    parts.mkdir(parents=True, exist_ok=True)

    tokens = 0
    for start in range(0, len(rows), BATCH):
        p = parts / f"{model}_{start:06d}.npy"
        if p.exists():
            continue
        # chống prompt quá dài: giới hạn 8000 ký tự (p95 chỉ ~331 token)
        texts = [r["prompt_text"][:8000] for r in rows[start:start + BATCH]]
        vecs, used = embed(texts, model, key)
        np.save(p, np.asarray(vecs, dtype=np.float32))
        tokens += used
        print(f"{min(start + BATCH, len(rows))}/{len(rows)} (token lô này: {used})", flush=True)

    mat = np.concatenate([np.load(parts / f"{model}_{s:06d}.npy") for s in range(0, len(rows), BATCH)])
    assert mat.shape[0] == len(rows), mat.shape
    np.save(out / f"embeddings_{model}.npy", mat)
    (out / "embedding_ids.json").write_text(json.dumps([r["sample_id"] for r in rows]), encoding="utf-8")
    (out / "embedding_meta.json").write_text(json.dumps({
        "model": model, "shape": list(mat.shape), "tokens_this_run": tokens,
        "norm_mean": float(np.linalg.norm(mat, axis=1).mean()),
    }, indent=2), encoding="utf-8")
    print("Xong:", mat.shape, "token lần chạy này:", tokens)


if __name__ == "__main__":
    main()
