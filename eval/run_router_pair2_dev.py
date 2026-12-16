"""Complete Pair 2 dev coverage on the follow-up ledger and time embedding requests."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
from time import monotonic

from dotenv import dotenv_values

from eval.fit_router_v2 import DIMENSIONS, EMBED_PRICE
from eval.guarded import BudgetExceededError, BudgetLedger
from eval.outcomes import append_row, read_rows
from eval.router_pair2 import (
    CHEAP,
    DATASET,
    EMBEDDING_SAMPLES,
    FOLLOWUP_LEDGER,
    GEMINI_USAGE,
    MATRIX,
    MODELS,
    automatic_dev,
)
from eval.run_clean_benchmark import (
    DEV_MAX_OUTPUT_TOKENS,
    RegressionEgress,
    _make_openai_client,
    _model_binding,
    _regression_safe_text,
    run_generator_arm,
)
from eval.run_router_comparison import BudgetedEmbeddings, require_egress_app
from src.core.config import get_settings
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import LiteLLMProvider
from src.gateway.embedding_classifier import DEFAULT_EMBEDDING_MODEL

FOLLOWUP_LIMIT = Decimal("0.10")


async def finish_answers(cases: list[dict], matrix: Path, ledger: BudgetLedger) -> str:
    target = matrix / CHEAP
    arm = MODELS[CHEAP]
    results = target / f"answers_{CHEAP}.jsonl"
    existing = read_rows(results)
    for case in cases:
        cid = case["case_id"]
        prior = existing.get(cid)
        if prior and (prior["outcome"] != "provider_error" or prior.get("pair2_retry")):
            continue
        for retry in ((True,) if prior else (False, True)):
            if retry and prior:
                delay = (prior.get("provider_rate_limit") or {}).get("retry_after_seconds", 0)
                await asyncio.sleep(max(arm.pause_s, delay))
            usage_rows = []

            def observe(usage, thoughts):
                usage_rows.append({"prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens,
                                   "thinking_tokens": thoughts})

            provider = LiteLLMProvider({CHEAP: _model_binding(arm, DEV_MAX_OUTPUT_TOKENS)}, observe_usage=observe)
            status = await run_generator_arm(
                arm, [case], target, ledger, retry_errors=retry, retry_rate_limits=False,
                provider=provider, save_dev_responses=True, row_metadata={"pair2_retry": retry},
            )
            result = read_rows(results).get(cid)
            if result is not None and result != prior:
                append_row(matrix / GEMINI_USAGE, {"case_id": cid, "retry": retry, "outcome": result["outcome"],
                                                  "usage": usage_rows})
            if status != "completed":
                return status
            if result is None or result["outcome"] != "provider_error":
                break
            prior = result
    return "completed"


def embedding_sample(cases: list[dict]) -> list[dict]:
    return [
        case
        for method, count in (("json", 10), ("reference", 6), ("tool", 4))
        for case in sorted(
            (row for row in cases if row["grading"] == method),
            key=lambda row: hashlib.sha256(row["case_id"].encode()).digest(),
        )[:count]
    ]


async def time_embeddings(cases: list[dict], matrix: Path, ledger: BudgetLedger) -> str:
    path = matrix / EMBEDDING_SAMPLES
    measured = read_rows(path)
    async with _make_openai_client(30) as client:
        for case in embedding_sample(cases):
            cid, app = case["case_id"], case["app_id"]
            if cid in measured:
                continue
            prompt = _regression_safe_text(case["prompt"])
            RegressionEgress(app).check(prompt)
            provider = BudgetedEmbeddings(client.embeddings.create, ledger, EMBED_PRICE, case_id=cid, app_id=app)
            started = monotonic()
            try:
                result = await provider.create(model=DEFAULT_EMBEDDING_MODEL, input=[prompt], dimensions=DIMENSIONS)
                tokens = result.usage.prompt_tokens if result.usage is not None else None
                status = "success"
            except BudgetExceededError:
                return "budget_stopped"
            except Exception as error:
                tokens, status = None, type(error).__name__
            append_row(path, {"case_id": cid, "grading": case["grading"], "status": status,
                              "latency_ms": (monotonic() - started) * 1000, "prompt_tokens": tokens})
    return "completed"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("gemini", "embedding"))
    parser.add_argument("--matrix", type=Path, default=MATRIX)
    parser.add_argument("--dotenv", type=Path, default=Path(".env"))
    parser.add_argument("--save-dev-responses", action="store_true")
    args = parser.parse_args()
    if args.provider == "gemini" and not args.save_dev_responses:
        parser.error("Gemini requires --save-dev-responses")
    if not args.matrix.resolve().is_relative_to(Path("data").resolve()):
        parser.error("Matrix must be under data/")
    env = dotenv_values(args.dotenv, encoding="utf-8-sig")
    model_key = "GEMINI_API_KEY" if args.provider == "gemini" else "OPENAI_API_KEY"
    for key in (model_key, "DATABASE_URL"):
        if env.get(key):
            os.environ[key] = env[key]
    get_settings.cache_clear()
    cases = automatic_dev(DATASET)
    settings, config = get_settings(), ActiveRoutingSettings()
    for app in sorted({case["app_id"] for case in cases}):
        require_egress_app(app, settings, config)
    ledger = BudgetLedger(args.matrix / FOLLOWUP_LEDGER, FOLLOWUP_LIMIT)
    run = finish_answers if args.provider == "gemini" else time_embeddings
    status = asyncio.run(run(cases, args.matrix, ledger))
    print(json.dumps({"provider": args.provider, "status": status, "ledger": ledger.totals()}, default=str))
    return int(status != "completed")


if __name__ == "__main__":
    raise SystemExit(main())
