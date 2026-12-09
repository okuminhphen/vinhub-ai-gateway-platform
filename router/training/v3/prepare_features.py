"""V3 bước 1: embedding e5-small (B1, 512) và đặc trưng số cho bộ dữ liệu v3 (bộ viết lại).

Đi đúng đường của runtime (parse_request_parts → format_request_text → encoder → extract_all_features_from_parsed),
nên đặc trưng lúc train trùng với lúc chạy thật.

Biến thể:
  rw          bản viết lại, cả 3.865 câu (3.561 train + 304 test), metadata như bản ghi
  rw_nometa   bản viết lại, metadata rỗng (chỉ đặc trưng khác; embedding không phụ thuộc metadata)
  orig_test   câu gốc của 304 câu test, có metadata (để so với số liệu cũ)
  nat         (tham số nat) 480 câu tự nhiên đo khả năng phân nhóm, data/bo_phu/requests_natural_v2.jsonl

Đầu ra: data/v3/emb_<rw|orig_test>.npy + .ids.json, data/v3/feat_<biến thể>.npz (ids, cols, X: mọi cột đặc trưng)
Chạy: python scripts/v3/prepare_features.py
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("IRT_ROUTER_NUM_THREADS", "6")
from irt_router import paths  # noqa: E402

paths.setup_cache_env()
import numpy as np  # noqa: E402

paths.enforce_torch_threads()
from irt_router.embedding.encoder import SentenceEncoder  # noqa: E402
from irt_router.features.request import extract_all_features_from_parsed, parse_request_parts  # noqa: E402
from irt_router.features.text import format_request_text  # noqa: E402

OUT = ROOT / "data" / "v3"


def load(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((ROOT / "artifacts" / "predictor" / "v2" / "config.json").read_text(encoding="utf-8"))["embedding"]
    enc = SentenceEncoder(cfg["hf_model"], max_length=int(cfg["max_length"]), prefix=cfg["prefix"],
                          pooling=cfg["pooling"], revision=cfg.get("revision"))
    rw = load(paths.BENCHMARK / "requests_rewritten.jsonl")
    orig_test = [r for r in load(paths.BENCHMARK / "requests.jsonl") if r["split"] == "test"]

    def run(recs: list[dict], name: str, emb: bool, drop_meta: bool = False) -> None:
        t0 = time.time()
        rows, seqs = [], []
        for r in recs:
            rr = dict(r)
            if drop_meta:
                rr["meta"] = {}
                rr["request"] = {k: v for k, v in r["request"].items() if k != "metadata"}
            parsed = parse_request_parts(rr)
            txt = format_request_text(parsed["full_question"], parsed["tools"], parsed["choices"], prefix=cfg["prefix"])
            n_full = enc.count_tokens(txt)
            n_q = enc.count_tokens(parsed["full_question"])
            f = extract_all_features_from_parsed(parsed, n_full, n_q)
            f["id"], f["split"] = r["id"], r["split"]
            rows.append(f)
            if emb:
                seqs.append(enc.sequence_b1(txt))
        cols = [c for c in rows[0] if c not in ("id", "split")]
        np.savez(OUT / f"feat_{name}.npz", ids=np.array([x["id"] for x in rows]), splits=np.array([x["split"] for x in rows]),
                 cols=np.array(cols), X=np.array([[float(x[c]) for c in cols] for x in rows], dtype=np.float64))
        if emb:
            E = enc.encode_sequences(seqs)
            np.save(OUT / f"emb_{name}.npy", E)
            (OUT / f"emb_{name}.ids.json").write_text(json.dumps([r["id"] for r in recs]), encoding="utf-8")
        print(f"{name}: {len(recs)} câu, {time.time() - t0:.0f}s", flush=True)

    if "nat" in sys.argv[1:]:
        run(load(paths.DATA / "bo_phu" / "requests_natural_v2.jsonl"), "nat", emb=True)
        return
    run(rw, "rw", emb=True)
    run(rw, "rw_nometa", emb=False, drop_meta=True)
    run(orig_test, "orig_test", emb=True)


if __name__ == "__main__":
    main()
