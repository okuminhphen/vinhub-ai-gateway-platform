"""Demo: gán nhãn độ khó (easy / medium / hard) cho prompt trong RouterBench.

Ý tưởng: RouterBench đã chấm điểm 11 model trên từng prompt (cột tên model, 0..1)
và ghi chi phí (cột '<model>|total_cost'). Độ khó của một prompt được suy ra từ
việc có bao nhiêu model trả lời đúng:

    pass_rate = (số model có điểm >= 0.5) / 11
    easy   : pass_rate >= 0.70   (đa số model, kể cả model rẻ, đều đúng)
    hard   : pass_rate <= 0.30   (gần như chỉ model mạnh/đắt, hoặc không model nào, đúng)
    medium : còn lại

Chạy:  python -I label_difficulty_demo.py <routerbench_0shot.pkl> [số_prompt=2] [seed=7]
Chỉ dùng thư viện pandas/numpy; file pickle đọc bằng unpickler có allowlist.
"""
import pickle
import random
import sys

import pandas as pd

MODELS = [
    "WizardLM/WizardLM-13B-V1.2", "claude-instant-v1", "claude-v1", "claude-v2",
    "gpt-3.5-turbo-1106", "gpt-4-1106-preview", "meta/code-llama-instruct-34b-chat",
    "meta/llama-2-70b-chat", "mistralai/mistral-7b-chat",
    "mistralai/mixtral-8x7b-chat", "zero-one-ai/Yi-34B-Chat",
]
CORRECT = 0.5
EASY_AT, HARD_AT = 0.70, 0.30

ALLOWED = {
    ("pandas.core.frame", "DataFrame"), ("pandas.core.internals.managers", "BlockManager"),
    ("pandas._libs.internals", "_unpickle_block"), ("pandas.core.indexes.base", "_new_Index"),
    ("pandas.core.indexes.base", "Index"), ("pandas.core.indexes.range", "RangeIndex"),
    ("numpy", "ndarray"), ("numpy", "dtype"), ("builtins", "slice"),
    ("numpy.core.multiarray", "_reconstruct"), ("numpy._core.multiarray", "_reconstruct"),
    ("numpy.core.numeric", "_frombuffer"), ("numpy._core.numeric", "_frombuffer"),
}


class SafeUnpickler(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) not in ALLOWED:
            raise pickle.UnpicklingError(f"blocked {module}.{name}")
        return super().find_class(module.replace("numpy.core.", "numpy._core."), name)


def load(path):
    with open(path, "rb") as fh:
        return SafeUnpickler(fh).load()


def prompt_text(value):
    """`prompt` có thể là chuỗi hoặc list chuỗi."""
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v) for v in value)
    return str(value)


def label_row(row):
    scores = {m: float(row[m]) for m in MODELS}
    costs = {m: float(row[f"{m}|total_cost"]) for m in MODELS}
    ok = [m for m, s in scores.items() if s >= CORRECT]
    pass_rate = len(ok) / len(MODELS)
    label = "easy" if pass_rate >= EASY_AT else "hard" if pass_rate <= HARD_AT else "medium"
    cheapest_ok = min(ok, key=costs.get) if ok else None
    return {
        "difficulty": label,
        "pass_rate": round(pass_rate, 2),
        "n_correct": len(ok),
        "models_correct": sorted(ok),
        "cheapest_correct_model": cheapest_ok,
        "cheapest_correct_cost_usd": costs[cheapest_ok] if cheapest_ok else None,
        "gpt-4 cost_usd": costs["gpt-4-1106-preview"],
    }


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # `python -I` bỏ qua PYTHONUTF8
    path = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 7
    df = load(path)
    print(f"Đã nạp {len(df):,} prompt, {len(MODELS)} model, các bộ: {df['eval_name'].nunique()}")

    labels = df.apply(label_row, axis=1, result_type="expand")
    print("\nPhân bố nhãn trên TOÀN BỘ dataset:")
    print((labels["difficulty"].value_counts(normalize=True).round(3) * 100).to_string())
    print("\nPhân bố theo bộ dữ liệu (eval_name):")
    print(pd.crosstab(df["eval_name"], labels["difficulty"]).to_string())

    # chọn n prompt ngẫu nhiên nhưng cố gắng lấy các nhãn khác nhau
    rng = random.Random(seed)
    picked, seen = [], set()
    for i in rng.sample(range(len(df)), len(df)):
        lab = labels.iloc[i]["difficulty"]
        if lab not in seen:
            picked.append(i)
            seen.add(lab)
        if len(picked) == n:
            break

    for i in picked:
        row, lab = df.iloc[i], labels.iloc[i]
        text = prompt_text(row["prompt"]).strip().replace("\n", " ")
        print("\n" + "=" * 78)
        print(f"sample_id={row['sample_id']}  eval_name={row['eval_name']}")
        print("PROMPT:", text[:300] + ("..." if len(text) > 300 else ""))
        for k, v in lab.items():
            print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
