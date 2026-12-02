"""Preprocess RouterBench: gán nhãn độ khó, lấy 10.000 prompt, chia 8000/1000/1000.

difficulty_score = 1 - trung bình điểm của 11 model (liên tục, 0 = dễ, 1 = khó)
difficulty       = easy (<=0.30) | medium (<=0.70) | hard (>0.70)
Câu 0/11 model đúng => score = 1.0 => hard.

Chạy: python -I preprocess_routerbench.py <routerbench_0shot.pkl> <thư_mục_ra> [seed=20261202]
Không gọi API. Chỉ ước lượng token/chi phí embedding.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from label_difficulty_demo import MODELS, SafeUnpickler, prompt_text  # noqa: E402

N_TOTAL, N_VAL, N_TEST = 10_000, 1_000, 1_000
PRICE_PER_M = {"text-embedding-3-small": 0.02, "text-embedding-3-large": 0.13}


def count_tokens(texts):
    try:
        import tiktoken
        enc = tiktoken.get_encoding("cl100k_base")
        return [len(enc.encode(t, disallowed_special=())) for t in texts], "tiktoken cl100k_base"
    except Exception:
        return [max(1, len(t) // 4) for t in texts], "ước lượng chars/4"


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    src, out = Path(sys.argv[1]), Path(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 20261202
    out.mkdir(parents=True, exist_ok=True)

    with open(src, "rb") as fh:
        df = SafeUnpickler(fh).load()

    perf = df[MODELS].astype(float)
    cost = df[[f"{m}|total_cost" for m in MODELS]].astype(float)
    cost.columns = MODELS
    df = df.assign(
        difficulty_score=(1 - perf.mean(axis=1)).round(4),
        n_models_correct=(perf >= 0.5).sum(axis=1),
    )
    df["difficulty"] = pd.cut(df["difficulty_score"], bins=[-0.01, 0.30, 0.70, 1.0],
                              labels=["easy", "medium", "hard"]).astype(str)
    correct_cost = cost.where(perf >= 0.5)
    arr = correct_cost.to_numpy()
    any_ok = ~np.isnan(arr).all(axis=1)
    best = np.where(any_ok, np.nanargmin(np.where(np.isnan(arr), np.inf, arr), axis=1), -1)
    df["cheapest_correct_model"] = [MODELS[i] if i >= 0 else "" for i in best]
    df["cheapest_correct_cost_usd"] = np.where(any_ok, np.nanmin(np.where(np.isnan(arr), np.inf, arr), axis=1), np.nan)
    df["gpt4_cost_usd"] = cost["gpt-4-1106-preview"]
    df["prompt_text"] = df["prompt"].map(prompt_text).str.strip()
    df = df[df["prompt_text"].str.len() > 0].drop_duplicates("prompt_text")
    print(f"Sau khử trùng/rỗng: {len(df):,} prompt")

    # lấy 10.000 prompt, phân tầng theo nhãn (giữ tỉ lệ gốc), cố định seed
    rng = np.random.default_rng(seed)
    frac = N_TOTAL / len(df)
    parts = [g.sample(n=round(len(g) * frac), random_state=int(rng.integers(1e9)))
             for _, g in df.groupby("difficulty")]
    sample = pd.concat(parts)
    if len(sample) > N_TOTAL:
        sample = sample.sample(N_TOTAL, random_state=seed)
    elif len(sample) < N_TOTAL:
        rest = df.drop(sample.index).sample(N_TOTAL - len(sample), random_state=seed)
        sample = pd.concat([sample, rest])

    # chia 8000/1000/1000, phân tầng theo nhãn
    sample = sample.sample(frac=1, random_state=seed)
    sample["split"] = "train"
    for lab, g in sample.groupby("difficulty"):
        n_v, n_t = round(len(g) * N_VAL / N_TOTAL), round(len(g) * N_TEST / N_TOTAL)
        sample.loc[g.index[:n_v], "split"] = "val"
        sample.loc[g.index[n_v:n_v + n_t], "split"] = "test"

    toks, how = count_tokens(sample["prompt_text"].tolist())
    sample["n_tokens"] = toks

    cols = ["sample_id", "eval_name", "prompt_text", "difficulty_score", "difficulty",
            "n_models_correct", "cheapest_correct_model", "cheapest_correct_cost_usd",
            "gpt4_cost_usd", "n_tokens", "split"]
    sample = sample[cols].reset_index(drop=True)
    sample.to_csv(out / "routerbench_10k_labeled.csv", index=False, encoding="utf-8")
    sample.head(5).to_csv(out / "routerbench_10k_preview.csv", index=False, encoding="utf-8")

    total = int(sum(toks))
    summary = {
        "n": len(sample), "seed": seed, "token_counter": how,
        "split_sizes": sample["split"].value_counts().to_dict(),
        "difficulty_by_split": pd.crosstab(sample["split"], sample["difficulty"]).to_dict("index"),
        "tokens_total": total, "tokens_mean": round(total / len(sample), 1),
        "tokens_p95": int(np.percentile(toks, 95)), "tokens_max": int(max(toks)),
        "embedding_cost_usd": {k: round(total / 1e6 * v, 4) for k, v in PRICE_PER_M.items()},
        "n_eval_names": int(sample["eval_name"].nunique()),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
