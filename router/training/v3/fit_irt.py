"""Tạo lại bảng IRT 2PL đạt/trượt (v3) từ dữ liệu có sẵn trong repo.

Đầu vào:
  data/benchmark/requests.jsonl     split, nhóm hành vi (provenance.irt_operation) của từng câu
  data/benchmark/matrix.jsonl.gz    đạt/trượt của 35.423 ô (model, câu)

Cách làm (giống fit của v1_retrain, nhưng chạy được ngay trong repo):
  - Chỉ dùng câu split = train (3.561 câu, chốt 2026-12-09). 304 câu test không đụng tới.
  - Câu dễ = cả 5 model rẻ đều có ô thật và đạt. Ô "câu dễ × model mạnh" còn thiếu được điền là đạt,
    chỉ trong bộ nhớ.
  - Fit MAP: θ[m, g] = θ_chung[m] + δ[m, g]; P = σ(a_i (θ[m, g_i] − b_i)), a riêng từng câu
    (src/irt_router/core/irt.py: fit_irt).
  - Tùy chọn: --boot B để tính sai số chuẩn θ bằng bootstrap theo câu.

Đầu ra:
  artifacts/predictor/v3/irt_params.json   θ 12 model × 6 nhóm, a, b, nhóm của các câu train
  reports/v3/fit_irt.md                    bảng θ, phân bố a/b, so với v1_retrain

Chạy: python scripts/fit_irt.py [--boot 100]
"""
from __future__ import annotations

import argparse
import gzip
import json
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from irt_router import paths  # noqa: E402
from irt_router.core import irt  # noqa: E402

WEAK_MODELS = ["qwen-flash", "gpt-5.6-luna", "gemini-3.1-flash-lite", "deepseek-v4-flash", "chat-claude-haiku-5-5"]
STRONG_MODELS = ["chat-claude-sonnet-5-5", "chat-claude-opus-5-5", "chat-gpt-6.2-sol", "chat-gemini-4-neon",
                 "chat-gemini-4-carbon", "chat-gemini-4-hydrogen", "chat-gpt-6.2-astra"]
FIT_MODELS = sorted(WEAK_MODELS + STRONG_MODELS)
GROUPS = ["Biến đổi", "Hành động", "Kiến thức", "Suy luận", "Sáng tạo", "Đọc"]
SHORT = {
    "chat-claude-haiku-5-5": "Haiku", "chat-claude-opus-5-5": "Opus", "chat-claude-sonnet-5-5": "Sonnet",
    "chat-gemini-4-carbon": "Carbon", "chat-gemini-4-hydrogen": "Hydrogen", "chat-gemini-4-neon": "Neon",
    "chat-gpt-6.2-astra": "Astra", "chat-gpt-6.2-sol": "Sol", "deepseek-v4-flash": "DeepSeek",
    "gemini-3.1-flash-lite": "Flash-Lite", "gpt-5.6-luna": "Luna", "qwen-flash": "Qwen",
}

OUT_DIR = paths.ARTIFACTS / "predictor" / "v3"
REPORT = paths.ROOT / "reports" / "v3" / "fit_irt.md"
V1_PARAMS = paths.ARTIFACTS / "predictor" / "v1_retrain" / "irt_params.json"


def load_cells() -> dict:
    group, split = {}, {}
    with (paths.BENCHMARK / "requests.jsonl").open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                group[r["id"]] = r["provenance"]["irt_operation"]
                split[r["id"]] = r["split"]
    train_ids = sorted(i for i, s in split.items() if s == "train")
    train_set = set(train_ids)

    passed: dict[tuple[str, str], int] = {}
    with gzip.open(paths.BENCHMARK / "matrix.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            c = json.loads(line)
            if c["item_id"] not in train_set or c["model"] not in FIT_MODELS:
                continue
            key = (c["item_id"], c["model"])
            assert key not in passed, f"trùng ô {key}"
            assert isinstance(c["pass"], bool), f"pass không phải bool tại {key}"
            passed[key] = int(c["pass"])

    real = [(it, group[it], m, passed[(it, m)], 1) for it in train_ids for m in FIT_MODELS if (it, m) in passed]
    easy = [it for it in train_ids if all(passed.get((it, w)) == 1 for w in WEAK_MODELS)]
    imputed = [(it, group[it], m, 1, 1) for it in easy for m in STRONG_MODELS if (it, m) not in passed]
    # kiểm giả thuyết câu dễ trên ô thật của model mạnh
    chk = [passed[(it, m)] for it in easy for m in STRONG_MODELS if (it, m) in passed]
    return {
        "train_ids": train_ids, "real": real, "imputed": imputed, "easy": easy,
        "easy_check": (int(sum(chk)), len(chk)),
        "n_test_items": sum(1 for s in split.values() if s == "test"),
    }


def bootstrap(cells, B: int, seed: int) -> np.ndarray:
    """θ[m, g] của B lần lấy mẫu lại theo câu → mảng [B, M, G]."""
    rng = random.Random(seed)
    by_item = defaultdict(list)
    for c in cells:
        by_item[c[0]].append(c)
    ids = sorted(by_item)
    out = np.full((B, len(FIT_MODELS), len(GROUPS)), np.nan)
    for bi in range(B):
        sample = []
        for r, it in enumerate(rng.choices(ids, k=len(ids))):
            sample.extend((f"{it}#{r}",) + c[1:] for c in by_item[it])
        f = irt.fit_irt(sample, max_iter=300)
        mi = {m: k for k, m in enumerate(f.models)}
        gi = {g: k for k, g in enumerate(f.groups)}
        tmg = f.theta_mg()
        for j, m in enumerate(FIT_MODELS):
            for k, g in enumerate(GROUPS):
                if m in mi and g in gi:
                    out[bi, j, k] = tmg[mi[m], gi[g]]
        if (bi + 1) % 10 == 0:
            print(f"  bootstrap {bi + 1}/{B}", flush=True)
    return out


def fmt(x: float, nd: int = 2) -> str:
    return f"{x:+.{nd}f}".replace(".", ",")


def stats(v: np.ndarray) -> str:
    q = np.percentile(v, [10, 50, 90])
    return (f"TB {v.mean():.3f}, SD {v.std(ddof=1):.3f}, min {v.min():.3f}, P10 {q[0]:.3f}, "
            f"trung vị {q[1]:.3f}, P90 {q[2]:.3f}, max {v.max():.3f}").replace(".", ",")


def write_report(params: dict, ds: dict, se: dict | None, elapsed: float) -> None:
    th = params["theta"]
    pass_rate = defaultdict(lambda: [0, 0])
    for c in ds["real"]:
        pass_rate[c[2]][0] += c[3]
        pass_rate[c[2]][1] += 1
    order = sorted(FIT_MODELS, key=lambda m: -np.mean([th[m][g] for g in GROUPS]))

    L = ["# Bảng IRT 2PL đạt/trượt (v3)", "",
         f"Tạo bằng `scripts/fit_irt.py`, {time.strftime('%Y-%m-%d')}. Tham số: `artifacts/predictor/v3/irt_params.json`.", "",
         "## Dữ liệu fit", "",
         "| | |", "|---|---|",
         f"| Câu train | {len(ds['train_ids']):,} (test {ds['n_test_items']} câu không dùng) |".replace(",", "."),
         f"| Ô thật | {len(ds['real']):,} |".replace(",", "."),
         f"| Ô điền (câu dễ × model mạnh) | {len(ds['imputed']):,} |".replace(",", "."),
         f"| Câu dễ (cả 5 model rẻ đạt) | {len(ds['easy']):,} |".replace(",", "."),
         f"| Kiểm câu dễ trên ô thật của model mạnh | {ds['easy_check'][0]:,}/{ds['easy_check'][1]:,} đạt ".replace(",", ".")
         + f"({100 * ds['easy_check'][0] / max(ds['easy_check'][1], 1):.1f}%) |".replace(".", ","),
         f"| Prior | θ_chung N(0, 1), δ N(0, 0,5), log a N(0, 0,5), b N(0, 2) |",
         f"| Thời gian fit | {elapsed:.1f} s |".replace(".", ","),
         "", "## θ theo model × nhóm", "",
         "Xếp theo trung bình 6 nhóm." + (" Số trong ngoặc là sai số chuẩn bootstrap." if se else ""), "",
         "| # | Model | Tỉ lệ đạt (ô thật) | θ chung | TB 6 nhóm | " + " | ".join(GROUPS) + " |",
         "|---:|---|---:|---:|---:|" + "---:|" * len(GROUPS)]
    for r, m in enumerate(order, 1):
        k, n = pass_rate[m]
        cells = []
        for g in GROUPS:
            s = fmt(th[m][g])
            if se:
                s += f" ({se[m][g]:.2f})".replace(".", ",")
            cells.append(s)
        rate = f"{100 * k / n:.1f}".replace(".", ",") + f"% ({n:,})".replace(",", ".")
        L.append(f"| {r} | {SHORT[m]} | {rate} | {fmt(th[m]['chung'])} | "
                 f"{fmt(float(np.mean([th[m][g] for g in GROUPS])))} | " + " | ".join(cells) + " |")
    a = np.array([v["a"] for v in params["items"].values()])
    b = np.array([v["b"] for v in params["items"].values()])
    gcount = Counter(v["group"] for v in params["items"].values())
    L += ["", "## Tham số câu", "",
          f"- b (độ khó): {stats(b)}",
          f"- a (độ phân biệt): {stats(a)}",
          "- Số câu theo nhóm: " + ", ".join(f"{g} {gcount[g]}" for g in GROUPS), ""]

    if V1_PARAMS.exists():
        v1 = json.loads(V1_PARAMS.read_text(encoding="utf-8"))
        t_new = np.array([[th[m][g] for g in GROUPS] for m in FIT_MODELS])
        t_old = np.array([[v1["theta"][m][g] for g in GROUPS] for m in FIT_MODELS])
        common = sorted(set(params["items"]) & set(v1["items"]))
        bn = np.array([params["items"][i]["b"] for i in common])
        bo = np.array([v1["items"][i]["b"] for i in common])
        an = np.array([params["items"][i]["a"] for i in common])
        ao = np.array([v1["items"][i]["a"] for i in common])
        def row(name, x, y):
            return (f"| {name} | {np.corrcoef(x, y)[0, 1]:.5f} | {np.abs(x - y).max():.2e} | "
                    f"{np.abs(x - y).mean():.2e} |").replace(".", ",")
        L += ["## So với v1_retrain", "",
              "| | Tương quan | Lệch tuyệt đối lớn nhất | Lệch tuyệt đối TB |", "|---|---:|---:|---:|",
              row("θ (12 × 6)", t_new.ravel(), t_old.ravel()),
              row(f"b ({len(common)} câu)", bn, bo), row(f"a ({len(common)} câu)", an, ao), ""]
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text("\n".join(L), encoding="utf-8")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--boot", type=int, default=0, help="số lần bootstrap để tính SE (0 = bỏ qua)")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    ds = load_cells()
    cells = sorted(ds["real"] + ds["imputed"], key=lambda c: (c[0], c[2]))
    print(f"Câu train {len(ds['train_ids'])}, ô thật {len(ds['real'])}, ô điền {len(ds['imputed'])}, "
          f"câu dễ {len(ds['easy'])}", flush=True)

    t0 = time.time()
    fit = irt.fit_irt(cells)
    elapsed = time.time() - t0
    assert fit.groups == GROUPS and fit.models == FIT_MODELS, (fit.groups, fit.models)
    print(f"Fit xong {elapsed:.1f}s, objective {fit.extra['objective']:.2f}", flush=True)

    params = fit.to_json()
    params.update({
        "model": "2PL đạt/trượt, a theo câu", "a_mode": "item",
        "dataset": "data/benchmark (requests.jsonl + matrix.jsonl.gz)", "splits_used": ["train"],
        "n_items": len(fit.items), "n_cells": len(cells), "n_real_cells": len(ds["real"]),
        "n_imputed_cells": len(ds["imputed"]), "seed": args.seed,
    })

    se = None
    if args.boot > 0:
        draws = bootstrap(cells, args.boot, args.seed)
        sd = np.nanstd(draws, axis=0, ddof=1)
        se = {m: {g: float(sd[j, k]) for k, g in enumerate(GROUPS)} for j, m in enumerate(FIT_MODELS)}
        params["bootstrap"] = {"B": args.boot, "theta_se": se}

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "irt_params.json").write_text(json.dumps(params, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(params, ds, se, elapsed)
    print(f"Đã ghi {OUT_DIR / 'irt_params.json'} và {REPORT}", flush=True)


if __name__ == "__main__":
    main()
