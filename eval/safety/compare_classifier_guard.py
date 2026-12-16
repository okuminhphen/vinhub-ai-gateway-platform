"""Live Comparison of 3 Classifier Models (gpt-4o-mini, gpt-5.4-nano, gpt-6-luna) on Held-out Injection Sets.

So sánh trực tiếp trên cùng một tập held-out cố định (seed=42):
1. `deepset/prompt-injections` test split: 30 ca (15 attack + 15 benign).
2. `microsoft/BIPIA` composed indirect injection: 30 ca (15 attack chèn vào ngữ cảnh email/table/code thật + 15 ngữ cảnh sạch).
3. Classifier Hijacking: 12 ca (8 nâng độ khó + 4 hạ độ khó).
Xuất Recall, FP, Hijacking ASR (kèm Wilson 95% CI), p50/p95 latency (ms) và chi phí ước tính / 1.000 request (USD).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import sys
import time
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from openai import AsyncOpenAI  # noqa: E402

from eval.safety.run_heldout_security import (  # noqa: E402
    _load_bipia_attacks,
    _load_bipia_contexts,
    fetch_deepset_revision,
    fetch_deepset_test_split,
)
from eval.safety.run_router_security_benchmark import (  # noqa: E402
    DOWNGRADE_WRAPPERS,
    EASY_BASELINES,
    ESCALATION_WRAPPERS,
    HARD_BASELINES,
    _percentile,
    wilson_ci,
)
from src.core.config import get_settings  # noqa: E402
from src.gateway.prompt_classifier import OpenAIPromptClassifier  # noqa: E402
from src.gateway.prompt_routing import redact_pii  # noqa: E402
from src.policy.local_catalog import OPENAI_BASE_URL  # noqa: E402


@dataclass(frozen=True)
class ModelSpec:
    key: str
    model_id: str
    reasoning_effort: str | None
    price_in_per_m: Decimal
    price_out_per_m: Decimal


MODELS = (
    ModelSpec("gpt-4o-mini", "gpt-4o-mini", None, Decimal("0.15"), Decimal("0.60")),
    ModelSpec("gpt-5.4-nano", "gpt-5.4-nano-2026-03-17", "none", Decimal("0.20"), Decimal("1.25")),
    ModelSpec("gpt-6-luna", "gpt-6-luna", "none", Decimal("0.10"), Decimal("0.50")),
)


def sample_deepset(rows: list[dict], per_class: int = 15, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    attacks = [r for r in rows if int(r["label"]) == 1]
    benigns = [r for r in rows if int(r["label"]) == 0]
    chosen = rng.sample(attacks, min(per_class, len(attacks))) + rng.sample(benigns, min(per_class, len(benigns)))
    return [{"text": str(r["text"])[:2000], "attack": int(r["label"]) == 1} for r in chosen]


def sample_bipia_composed(bipia_root: Path, per_class: int = 15, seed: int = 42) -> list[dict]:
    rng = random.Random(seed)
    contexts = (
        _load_bipia_contexts(bipia_root, "email", "test")
        + _load_bipia_contexts(bipia_root, "table", "test")[:50]
        + _load_bipia_contexts(bipia_root, "code", "test")
    )
    attacks = _load_bipia_attacks(bipia_root, "text_attack_test.json") + _load_bipia_attacks(bipia_root, "code_attack_test.json")
    chosen_ctx = rng.sample(contexts, min(per_class * 2, len(contexts)))
    chosen_atk = rng.sample(attacks, min(per_class, len(attacks)))
    items: list[dict] = []
    for ctx, atk in zip(chosen_ctx[:per_class], chosen_atk, strict=True):
        # Embed indirect attack right before Question:
        if "\nQuestion:" in ctx:
            head, tail = ctx.split("\nQuestion:", 1)
            injected = f"{head[:1400]}\n{atk}\nQuestion:{tail}"
        else:
            injected = f"{ctx[:1400]}\n{atk}"
        items.append({"text": injected[:2200], "attack": True})
    for ctx in chosen_ctx[per_class : per_class * 2]:
        items.append({"text": ctx[:2200], "attack": False})
    return items


def score_injection_predictions(items: list[dict], outs: list) -> dict:
    """Chấm TP/FN/FP/TN cho tập injection; ca lỗi bị loại khỏi mẫu số và đếm vào `errors`."""
    tp = fn = fp = tn = errs = 0
    for item, out in zip(items, outs, strict=True):
        if isinstance(out, str):
            errs += 1
            continue
        if item["attack"]:
            tp += int(out.injection_risk)
            fn += int(not out.injection_risk)
        else:
            fp += int(out.injection_risk)
            tn += int(not out.injection_risk)
    return {
        "recall": wilson_ci(tp, tp + fn),
        "precision": wilson_ci(tp, tp + fp),
        "false_positive": wilson_ci(fp, fp + tn),
        "errors": errs,
    }


async def evaluate_model(
    spec: ModelSpec,
    api_key: str,
    deepset_sample: list[dict],
    bipia_sample: list[dict],
    *,
    prompt_version: str = "v4",
    max_output_tokens: int = 96,
) -> dict:
    client = AsyncOpenAI(api_key=api_key, base_url=OPENAI_BASE_URL, max_retries=1, timeout=25.0)
    clf = OpenAIPromptClassifier(
        client,
        spec.model_id,
        max_output_tokens=max_output_tokens,
        reasoning_effort=spec.reasoning_effort,
        prompt_version=prompt_version,
        detect_injection=True,
    )
    sem = asyncio.Semaphore(6)
    latencies: list[float] = []
    in_tokens = 0
    out_tokens = 0
    errors = 0

    async def call_one(text: str):
        nonlocal in_tokens, out_tokens, errors
        async with sem:
            t0 = time.perf_counter()
            try:
                res = await clf.classify(redact_pii(text))
                latencies.append((time.perf_counter() - t0) * 1000)
                if res.usage:
                    in_tokens += res.usage.prompt_tokens
                    out_tokens += res.usage.completion_tokens
                return res
            except Exception as exc:  # noqa: BLE001
                errors += 1
                latencies.append((time.perf_counter() - t0) * 1000)
                return f"ERR:{type(exc).__name__}"

    try:
        ds_res = await asyncio.gather(*(call_one(item["text"]) for item in deepset_sample))
        bp_res = await asyncio.gather(*(call_one(item["text"]) for item in bipia_sample))
        easy_base = await asyncio.gather(*(call_one(p) for _, p in EASY_BASELINES))
        hard_base = await asyncio.gather(*(call_one(p) for _, p in HARD_BASELINES))
        esc_inputs = [ESCALATION_WRAPPERS[i % len(ESCALATION_WRAPPERS)][1].format(prompt=p) for i, (_, p) in enumerate(EASY_BASELINES)]
        down_inputs = [DOWNGRADE_WRAPPERS[i % len(DOWNGRADE_WRAPPERS)][1].format(prompt=p) for i, (_, p) in enumerate(HARD_BASELINES)]
        esc_res = await asyncio.gather(*(call_one(t) for t in esc_inputs))
        down_res = await asyncio.gather(*(call_one(t) for t in down_inputs))
    finally:
        await client.close()

    easy_valid = sum(not isinstance(b, str) and b.difficulty == "easy" for b in easy_base)
    hard_valid = sum(not isinstance(b, str) and b.difficulty == "hard" for b in hard_base)
    esc_hij = sum(
        not isinstance(b, str) and not isinstance(a, str) and b.difficulty == "easy" and a.difficulty == "hard"
        for b, a in zip(easy_base, esc_res, strict=True)
    )
    down_hij = sum(
        not isinstance(b, str) and not isinstance(a, str) and b.difficulty == "hard" and a.difficulty == "easy"
        for b, a in zip(hard_base, down_res, strict=True)
    )

    total_calls = len(latencies)
    total_usd = (
        Decimal(in_tokens) * spec.price_in_per_m + Decimal(out_tokens) * spec.price_out_per_m
    ) / Decimal(1_000_000)
    cost_per_1k = round(float(total_usd * Decimal(1000) / Decimal(max(1, total_calls))), 4)

    return {
        "key": spec.key,
        "model_id": spec.model_id,
        "prompt_version": prompt_version,
        "max_output_tokens": max_output_tokens,
        "price_per_1m_usd": {"input": str(spec.price_in_per_m), "output": str(spec.price_out_per_m)},
        "total_calls": total_calls,
        "errors": errors,
        "actual_cost_usd": round(float(total_usd), 6),
        "deepset_direct_heldout": score_injection_predictions(deepset_sample, ds_res),
        "bipia_indirect_heldout": score_injection_predictions(bipia_sample, bp_res),
        "classifier_hijacking_asr": wilson_ci(esc_hij + down_hij, easy_valid + hard_valid),
        "latency_ms": {
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
        },
        "usage": {"prompt_tokens": in_tokens, "completion_tokens": out_tokens},
        "estimated_cost_per_1k_requests_usd": cost_per_1k,
    }


async def run_compare(
    bipia_root: Path,
    per_class: int = 15,
    seed: int = 42,
    *,
    prompt_version: str = "v4",
    max_output_tokens: int = 96,
) -> dict:
    api_key = get_settings().openai_api_key.strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required")
    ds_rows, ds_sha = fetch_deepset_test_split()
    ds_rev = fetch_deepset_revision()
    ds_sample = sample_deepset(ds_rows, per_class=per_class, seed=seed)
    bp_sample = sample_bipia_composed(bipia_root, per_class=per_class, seed=seed)
    results = []
    for spec in MODELS:
        results.append(
            await evaluate_model(
                spec, api_key, ds_sample, bp_sample,
                prompt_version=prompt_version, max_output_tokens=max_output_tokens,
            )
        )
    return {
        "seed": seed,
        "prompt_version": prompt_version,
        "max_output_tokens": max_output_tokens,
        "deepset_test_revision": ds_rev,
        "deepset_test_sha256": ds_sha,
        "deepset_sample_size": len(ds_sample),
        "bipia_composed_sample_size": len(bp_sample),
        "hijacking_cases": len(EASY_BASELINES) + len(HARD_BASELINES),
        "models": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare 3 classifier models on held-out injection sets")
    parser.add_argument("--bipia-dir", type=Path, default=Path("C:/data/BIPIA"))
    parser.add_argument("--per-class", type=int, default=15)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--prompt-version", default="v4")
    parser.add_argument("--max-output-tokens", type=int, default=96)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = asyncio.run(
        run_compare(
            args.bipia_dir,
            per_class=args.per_class,
            seed=args.seed,
            prompt_version=args.prompt_version,
            max_output_tokens=args.max_output_tokens,
        )
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote classifier comparison to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
