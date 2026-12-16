"""Operator-run Pair 2 assessment. The lock and SHA are verified before any dispatch."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

from eval.guarded import BudgetExceededError, BudgetLedger
from eval.heldout_dispatch import DAILY_QUOTA_REASON, DailyQuotaError, ProviderPacer, SharedGeneration
from eval.heldout_rate_preflight import (
    GENERATION_MODE,
    PREFLIGHT_REPORT,
    load_preflight,
    locked_candidate,
    preflight_main,
)
from eval.heldout_runs import PAIR2_SCHEMA, VOID_ERROR_RATE, claim, run_attempt, write_new
from eval.router_pair2 import AUTO, MODELS, generator_terms
from eval.router_pair2_metrics import STRATEGIES, Measurement, paired_metrics
from eval.run_clean_benchmark import _live_provider, _make_openai_client
from eval.run_router_comparison import require_egress_app
from eval.run_router_heldout_final import OUT, BoundProviders, evaluate, load_sealed
from src.core.config import get_settings
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.learned_router import LearnedRouterClassifier

REPORT_SCHEMA = PAIR2_SCHEMA


def summarize(results: list[dict], expected: int) -> dict:
    rows: dict[str, dict[int, Measurement]] = {name: {} for name in STRATEGIES}
    for result in results:
        rows[result["strategy"]][result["case_number"]] = Measurement(
            result["status"] == "correct", Decimal(result["usd"]) if result["usd"] is not None else None,
            Decimal(result["router_usd"]) if result["router_usd"] is not None else None,
            result["latency_ms"], result["router_ms"], result["selected_strong"],
        )
    return paired_metrics(rows, expected)


async def run(rows: list[dict], lock: dict, families: Path, target: Path, budget: Decimal,
              pauses: dict[str, float], call_limits: dict[str, int] | None = None) -> int:
    provider = BoundProviders({key: _live_provider(arm) for key, arm in MODELS.items()})
    ledger = BudgetLedger(target / "budget_ledger.jsonl", budget)
    pacer = ProviderPacer(pauses, call_limits=call_limits)
    results, last_call = [], {}
    quota_provider = None
    async with _make_openai_client(30) as client:
        estimators = {
            name: LearnedRouterClassifier.from_file(families / f"{name}.json", client=client,
                                                    expected_sha256=family["sha256"])
            for name, family in lock["families"].items() if family["config"]["kind"] in ("logistic", "knn")
        }
        with (target / "progress.jsonl").open("x", encoding="utf-8") as progress:
            for index, row in enumerate(rows, start=1):
                shared = SharedGeneration()
                for strategy in STRATEGIES:
                    if ledger.exhausted:
                        break
                    try:
                        result = await evaluate(row, index, strategy, lock, estimators.get(strategy), ledger, provider,
                                                client, last_call, pair2_terms=generator_terms, pacer=pacer, shared=shared)
                    except DailyQuotaError as error:
                        quota_provider = error.provider
                        break
                    except BudgetExceededError:
                        break
                    results.append(result)
                    progress.write(json.dumps(result, ensure_ascii=False) + "\n")
                    progress.flush()
                    os.fsync(progress.fileno())
                if ledger.exhausted or quota_provider:
                    break
    summary = summarize(results, len(rows))
    expected = len(rows) * len(STRATEGIES)
    errors = sum(row["status"] == "provider_error" for row in results)
    if len(results) < expected:
        finish_status = "daily_quota_stopped" if quota_provider else "budget_stopped" if ledger.exhausted else "interrupted"
    else:
        finish_status = "provider_error" if Decimal(errors) / expected > VOID_ERROR_RATE else "completed"
    started = json.loads((target / "started.json").read_bytes())
    entries = ledger.call_entries()
    provider_calls = Counter(entry["model"] for entry in entries)
    reuses = Counter()
    for result in results:
        reuses[result["strategy"]] += result.get("generation_reuses", 0)
    write_new(target / "report.json", {
        "schema": REPORT_SCHEMA, "test_sha256": target.name, "automatic_cases": len(rows),
        "finish_status": finish_status, "measurements": len(results), "provider_errors": errors,
        "generation_mode": GENERATION_MODE, "provider_calls_by_model": dict(provider_calls),
        "generation_reuses_by_strategy": {strategy: reuses[strategy] for strategy in STRATEGIES},
        **({"stop_reason": DAILY_QUOTA_REASON, "quota_provider": quota_provider} if quota_provider else {}),
        **{key: started[key] for key in ("attempt", "void_record", "candidate_lock_sha256") if key in started},
        "metrics": summary, "candidate": lock, "ledger": {k: str(v) for k, v in ledger.totals().items()},
        "overhead": {
            "retry_counts": {strategy: {vendor: pacer.retries.get(strategy, {}).get(vendor, 0) for vendor in pauses}
                             for strategy in STRATEGIES},
            "pause_s": pauses,
            **{field: str(sum((Decimal(result[field]) for result in results if result[field] is not None), Decimal(0)))
               for field in ("error_retry_usd", "pending_usd")},
        },
    })
    if quota_provider:
        print(f"Dừng Pair 2 · {DAILY_QUOTA_REASON} ({quota_provider}).")
    return int(ledger.exhausted or finish_status != "completed")


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    if arguments[:1] == ["preflight"]:
        return preflight_main(arguments[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--sealed-test", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--budget-usd", required=True, type=Decimal)
    parser.add_argument("--rate-preflight", default=PREFLIGHT_REPORT, type=Path)
    args = parser.parse_args(arguments)
    try:
        current, lock_sha = locked_candidate(args.families, args.candidate_lock)
        run_attempt(OUT, args.expected_sha256, lock_sha)
        if not args.budget_usd.is_finite() or args.budget_usd <= 0:
            raise ValueError("Budget must be positive and finite")
        load_preflight(args.rate_preflight, lock_sha, current)
        rows = [row for row in load_sealed(args.sealed_test, args.expected_sha256) if row["grading"] in AUTO]
        if not rows:
            raise ValueError("No automatically graded cases")
        pauses, caps = load_preflight(args.rate_preflight, lock_sha, current, len(rows),
                                      sum(row["grading"] == "tool" for row in rows))
        settings, config = get_settings(), ActiveRoutingSettings()
        for app in sorted({row["app_id"] for row in rows}):
            require_egress_app(app, settings, config)
        if not settings.openai_api_key.strip() or not settings.gemini_api_key.strip():
            raise ValueError("Missing provider configuration")
        target = claim(OUT, args.expected_sha256, current, len(rows), lock_sha=lock_sha)
        return asyncio.run(run(rows, current, args.families, target, args.budget_usd, pauses, caps))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, SystemExit):
        # Keep provider payloads and sealed cases out of operator output.
        print("Dừng Pair 2 · kiểm tra khóa, dữ liệu niêm phong, egress, provider hoặc ngân sách.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
