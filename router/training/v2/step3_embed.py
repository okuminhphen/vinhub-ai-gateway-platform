"""Bước 3 v2 (Embedding bản viết lại):
  - CHỈ tính và lưu embedding e5-small B1 (512 token) cho 3.560 câu bản viết lại có split='train'
    ra data/router/v2/emb/A2_e5_small_rewritten.npy, kèm file id theo thứ tự dòng
    data/router/v2/emb/A2_e5_small_rewritten.ids.json.
  - Embedding bản gốc dùng lại trực tiếp data/router/v1/emb/A2_e5_small.npy, KHÔNG tính lại.
  - TUYỆT ĐỐI KHÔNG đọc hay embed 305 câu test (split='test').
"""
from __future__ import annotations

import argparse
import ctypes
import datetime as dt
import gc
import json
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
V1_SCRIPTS = ROOT / "scripts" / "router" / "v1"
sys.path.insert(0, str(V1_SCRIPTS))
sys.path.insert(0, str(HERE))

import env_guard  # noqa: E402

env_guard.setup_env(num_threads=1)

import torch  # noqa: E402

env_guard.enforce_torch_single_thread()
torch.set_default_dtype(torch.float32)

import numpy as np  # noqa: E402

from request_utils import format_request_text, parse_request_parts  # noqa: E402

V2_REWRITE_DIR = ROOT / "data" / "router" / "v2_rewrite"
V1_ROUTER_DIR = ROOT / "data" / "router" / "v1"
OUT_DIR = ROOT / "data" / "router" / "v2"
EMB_DIR = OUT_DIR / "emb"

MODEL_CATALOG: dict[str, dict[str, Any]] = {
    "e5_base": {
        "hf_model": "intfloat/multilingual-e5-base",
        "max_length": 512,
        "prefix": "query: ",
        "pooling": "mean",
        "trust_remote_code": False,
        "token_budget": 2048,
        "max_bs": 16,
    },
    "e5_small": {
        "hf_model": "intfloat/multilingual-e5-small",
        "max_length": 512,
        "prefix": "query: ",
        "pooling": "mean",
        "trust_remote_code": False,
        "token_budget": 2048,
        "max_bs": 16,
    },
}


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


_psapi = ctypes.WinDLL("psapi.dll")
_kernel32 = ctypes.WinDLL("kernel32.dll")
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_psapi.GetProcessMemoryInfo.argtypes = [
    wintypes.HANDLE,
    ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
    wintypes.DWORD,
]
_psapi.GetProcessMemoryInfo.restype = wintypes.BOOL


def get_ram_mb() -> tuple[float, float]:
    counters = _PROCESS_MEMORY_COUNTERS()
    counters.cb = ctypes.sizeof(counters)
    ok = _psapi.GetProcessMemoryInfo(_kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb)
    if not ok:
        return 0.0, 0.0
    return counters.WorkingSetSize / (1024 * 1024), counters.PeakWorkingSetSize / (1024 * 1024)


def load_rewritten_train_texts(prefix: str) -> tuple[list[str], list[str]]:
    """Đọc CHỈ split=='train' (3.560 câu viết lại) từ requests_rewritten.jsonl."""
    rew_pairs: list[tuple[str, str]] = []
    for line in (V2_REWRITE_DIR / "requests_rewritten.jsonl").open(encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r["split"] != "train":
            continue
        p = parse_request_parts(r)
        txt = format_request_text(p["full_question"], p["tools"], p["choices"], prefix=prefix)
        rew_pairs.append((r["id"], txt))

    rew_pairs.sort(key=lambda x: x[0])
    assert len(rew_pairs) == 3560
    return [x[0] for x in rew_pairs], [x[1] for x in rew_pairs]


def load_hf_encoder(hf_model: str, trust_remote_code: bool = False, revision: str | None = None):
    from huggingface_hub import snapshot_download
    from transformers import AutoConfig, AutoModel, AutoTokenizer

    env_guard.enforce_torch_single_thread()
    torch.set_default_dtype(torch.float32)
    allow = [
        "config.json",
        "pytorch_model.bin",
        "model.safetensors",
        "tokenizer*",
        "sentencepiece*",
        "special_tokens_map.json",
        "vocab*",
        "merges.txt",
    ]
    try:
        snap_dir = Path(snapshot_download(hf_model, allow_patterns=allow, local_files_only=True))
    except Exception:
        snap_dir = Path(snapshot_download(hf_model, allow_patterns=allow))

    tokenizer = AutoTokenizer.from_pretrained(snap_dir)
    tokenizer.model_max_length = 10**9

    bin_path = snap_dir / "pytorch_model.bin"
    if bin_path.exists():
        cfg = AutoConfig.from_pretrained(snap_dir)
        with torch.device("meta"):
            model = AutoModel.from_config(cfg)
        sd = torch.load(bin_path, map_location="cpu", weights_only=True, mmap=True)
        model.load_state_dict(sd, strict=False, assign=True)
        if hasattr(model, "embeddings"):
            emb = model.embeddings
            if hasattr(emb, "position_ids") and emb.position_ids.device.type == "meta":
                pos = torch.arange(cfg.max_position_embeddings, dtype=torch.long).expand((1, -1))
                emb.register_buffer("position_ids", pos, persistent=False)
            if hasattr(emb, "token_type_ids") and emb.token_type_ids.device.type == "meta":
                tt = torch.zeros((1, cfg.max_position_embeddings), dtype=torch.long)
                emb.register_buffer("token_type_ids", tt, persistent=False)
    else:
        model = AutoModel.from_pretrained(snap_dir, torch_dtype=torch.float32)
    model.eval()
    env_guard.enforce_torch_single_thread()
    return tokenizer, model


def pool_hidden(last_hidden, attn_mask, pooling: str):
    if pooling == "cls":
        return last_hidden[:, 0]
    masked = last_hidden.masked_fill(~attn_mask[..., None].bool(), 0.0)
    return masked.sum(dim=1) / attn_mask.sum(dim=1)[..., None].clamp(min=1e-9)


def build_chunks_b1(full_texts: list[str], tokenizer: Any, max_len: int) -> tuple[list[list[list[int]]], int]:
    sep_id = tokenizer.sep_token_id
    item_chunks: list[list[list[int]]] = []
    n_trunc = 0
    for txt in full_texts:
        ids = tokenizer.encode(txt, truncation=False, add_special_tokens=True)
        if len(ids) > max_len:
            n_trunc += 1
            seq = ids[: max_len - 1] + [sep_id]
        else:
            seq = ids
        item_chunks.append([seq])
    return item_chunks, n_trunc


def encode_chunk_list(
    model: Any,
    indices: list[int],
    item_chunks: list[list[list[int]]],
    pad_id: int,
    pooling: str,
    token_budget: int,
    max_bs: int,
    hidden_size: int,
) -> tuple[dict[int, np.ndarray], float]:
    flat: list[tuple[int, list[int], int]] = []
    counts: dict[int, int] = {}
    for idx in indices:
        chs = item_chunks[idx]
        counts[idx] = len(chs)
        for seq in chs:
            flat.append((idx, seq, len(seq)))

    if not flat:
        return {idx: np.zeros(hidden_size, dtype=np.float32) for idx in indices}, get_ram_mb()[1]

    flat.sort(key=lambda x: x[2])
    batches: list[list[tuple[int, list[int], int]]] = []
    cur: list[tuple[int, list[int], int]] = []
    cur_max = 0
    for rec in flat:
        l = rec[2]
        if l > 768:
            if cur:
                batches.append(cur)
                cur = []
                cur_max = 0
            batches.append([rec])
            continue
        nm = max(cur_max, l)
        if cur and (len(cur) >= max_bs or (len(cur) + 1) * nm > token_budget):
            batches.append(cur)
            cur = [rec]
            cur_max = l
        else:
            cur.append(rec)
            cur_max = nm
    if cur:
        batches.append(cur)

    accum: dict[int, np.ndarray] = {}
    max_peak_mb = 0.0
    with torch.inference_mode():
        for b in batches:
            max_l = max(r[2] for r in b)
            bs = len(b)
            inp = torch.full((bs, max_l), pad_id, dtype=torch.long)
            msk = torch.zeros((bs, max_l), dtype=torch.long)
            for k, r in enumerate(b):
                seq = r[1]
                inp[k, : len(seq)] = torch.tensor(seq, dtype=torch.long)
                msk[k, : len(seq)] = 1
            out = model(input_ids=inp, attention_mask=msk)
            pooled = pool_hidden(out.last_hidden_state, msk, pooling)
            arr = pooled.cpu().numpy().astype(np.float32)
            del out, pooled, inp, msk
            _, peak_mb = get_ram_mb()
            if peak_mb > max_peak_mb:
                max_peak_mb = peak_mb
            for k, r in enumerate(b):
                it_i = r[0]
                if it_i not in accum:
                    accum[it_i] = arr[k].copy()
                else:
                    accum[it_i] += arr[k]

    res: dict[int, np.ndarray] = {}
    for idx in indices:
        if counts.get(idx, 0) == 0 or idx not in accum:
            res[idx] = np.zeros(hidden_size, dtype=np.float32)
        else:
            v = accum[idx] / float(counts[idx])
            nrm = float(np.linalg.norm(v))
            if nrm > 0:
                v = v / nrm
            res[idx] = v.astype(np.float32)
    return res, max_peak_mb


def run_worker(cfg_name: str, model_key: str, b_mode: str, force: bool = False) -> None:
    env_guard.enforce_torch_single_thread()
    torch.set_default_dtype(torch.float32)
    EMB_DIR.mkdir(parents=True, exist_ok=True)

    out_stem = f"{cfg_name}_rewritten"
    done_p = EMB_DIR / f"{out_stem}.DONE"
    npy_p = EMB_DIR / f"{out_stem}.npy"
    ids_p = EMB_DIR / f"{out_stem}.ids.json"
    meta_p = EMB_DIR / f"{out_stem}.meta.json"
    ckpt_npy = EMB_DIR / f"{out_stem}.ckpt.npy"
    ckpt_json = EMB_DIR / f"{out_stem}.ckpt.json"

    if not force and done_p.exists() and npy_p.exists() and ids_p.exists():
        arr_chk = np.load(npy_p, mmap_mode="r")
        if arr_chk.shape[0] == 3560:
            print(f"[v2/embed] {out_stem} đã hoàn tất trước đó ({arr_chk.shape}).", flush=True)
            return

    mspec = MODEL_CATALOG[model_key]
    assert b_mode == "B1"
    rew_ids, full_texts = load_rewritten_train_texts(mspec["prefix"])
    n_items = len(full_texts)
    assert n_items == 3560

    t_load0 = time.perf_counter()
    tokenizer, model = load_hf_encoder(
        mspec["hf_model"],
        trust_remote_code=mspec["trust_remote_code"],
        revision=mspec.get("revision"),
    )
    t_load = time.perf_counter() - t_load0
    hidden_size = int(model.config.hidden_size)
    pad_id = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else 0
    _, peak_load = get_ram_mb()

    q_chunks, n_trunc = build_chunks_b1(full_texts, tokenizer, int(mspec["max_length"]))
    del full_texts
    gc.collect()
    work_lens = [sum(len(ch) for ch in q_chunks[i]) for i in range(n_items)]

    if ckpt_npy.exists() and ckpt_json.exists() and not force:
        emb = np.load(ckpt_npy)
        ck = json.loads(ckpt_json.read_text(encoding="utf-8"))
        done_mask = np.array(ck["done_mask"], dtype=bool)
        prev_elapsed = float(ck.get("encode_s", 0.0))
        peak_all = float(ck.get("peak_ram_mb", peak_load))
    else:
        emb = np.zeros((n_items, hidden_size), dtype=np.float32)
        done_mask = np.zeros(n_items, dtype=bool)
        prev_elapsed = 0.0
        peak_all = float(peak_load)

    order_all = sorted(range(n_items), key=lambda i: work_lens[i])
    remaining = [i for i in order_all if not done_mask[i]]
    blk_size = 320
    t_enc0 = time.perf_counter()

    for s_pos in range(0, len(remaining), blk_size):
        sub = remaining[s_pos : s_pos + blk_size]
        v_q, pk_b = encode_chunk_list(
            model, sub, q_chunks, pad_id, mspec["pooling"], mspec["token_budget"], mspec["max_bs"], hidden_size
        )
        if pk_b > peak_all:
            peak_all = pk_b
        for idx in sub:
            emb[idx] = v_q[idx]
            done_mask[idx] = True

        cur_el = prev_elapsed + (time.perf_counter() - t_enc0)
        n_done = int(done_mask.sum())
        np.save(ckpt_npy, emb)
        ckpt_json.write_text(
            json.dumps({"done_mask": done_mask.tolist(), "encode_s": cur_el, "peak_ram_mb": peak_all}),
            encoding="utf-8",
        )
        rate = max(n_done, 1) / max(cur_el, 1e-6)
        eta_m = (n_items - n_done) / max(rate, 1e-6) / 60.0
        print(
            f"[{out_stem}] {n_done}/{n_items} | {cur_el:.1f}s | {rate:.2f} câu/s | ETA {eta_m:.1f}p | peak={peak_all:.0f}MB",
            flush=True,
        )

    t_encode = prev_elapsed + (time.perf_counter() - t_enc0)
    assert emb.shape == (n_items, hidden_size)
    assert not np.isnan(emb).any() and not np.isinf(emb).any()
    assert bool(done_mask.all())

    np.save(npy_p, emb)
    ids_p.write_text(json.dumps(rew_ids, ensure_ascii=False, indent=1), encoding="utf-8")
    if ckpt_npy.exists():
        ckpt_npy.unlink()
    if ckpt_json.exists():
        ckpt_json.unlink()

    v1_meta_p = V1_ROUTER_DIR / "emb" / f"{cfg_name}.meta.json"
    bench_1thread = {}
    if v1_meta_p.exists():
        bench_1thread = json.loads(v1_meta_p.read_text(encoding="utf-8")).get("bench_1thread", {})

    meta: dict[str, Any] = {
        "cfg": out_stem,
        "base_cfg": cfg_name,
        "model_key": model_key,
        "hf_model": mspec["hf_model"],
        "max_length": mspec["max_length"],
        "prefix": mspec["prefix"],
        "pooling": mspec["pooling"],
        "b_mode": b_mode,
        "shape": list(emb.shape),
        "ids_file": ids_p.name,
        "orig_emb_reused_from": str(V1_ROUTER_DIR / "emb" / f"{cfg_name}.npy"),
        "n_rew_train": 3560,
        "n_test_touched": 0,
        "n_truncated": n_trunc,
        "pct_truncated": round(100.0 * n_trunc / n_items, 2),
        "load_time_s": round(t_load, 2),
        "encode_new_time_s": round(t_encode, 2),
        "bench_1thread": bench_1thread,
        "peak_ram_mb": round(peak_all, 1),
        "created_at": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    meta_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    done_p.write_text(json.dumps({"cfg": out_stem, "status": "DONE", "shape": list(emb.shape)}, indent=2), encoding="utf-8")
    print(f"[{out_stem}] HOÀN TẤT -> {npy_p} ({t_encode:.1f}s, peak={peak_all:.1f} MB)", flush=True)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--worker", nargs=3, metavar=("CFG", "MODEL_KEY", "B_MODE"), default=None)
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    if args.worker:
        cfg_n, m_k, b_m = args.worker
        run_worker(cfg_n, m_k, b_m, force=args.force)
        return

    py_exe = str(ROOT / ".venv" / "Scripts" / "python.exe")
    cmd = [py_exe, str(Path(__file__).resolve()), "--worker", "A2_e5_small", "e5_small", "B1"]
    if args.force:
        cmd.append("--force")
    subprocess.run(cmd, check=True)


if __name__ == "__main__":
    main()
