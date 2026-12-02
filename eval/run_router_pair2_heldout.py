"""Operator-run Pair 2 assessment. The lock and SHA are verified before any dispatch."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from decimal import Decimal
from pathlib import Path

from eval.guarded import BudgetExceededError, BudgetLedger
from eval.router_pair2 import AUTO, MODELS, candidate_lock, generator_terms
from eval.router_pair2_metrics import STRATEGIES, Measurement, paired_metrics
from eval.run_clean_benchmark import _live_provider, _make_openai_client
from eval.run_router_comparison import require_egress_app
from eval.run_router_heldout_final import OUT, BoundProviders, claim, evaluate, load_sealed, write_new
from src.config import get_settings
from src.services.active_gateway import ActiveRoutingSettings
from src.services.learned_router import LearnedRouterClassifier

REPORT_SCHEMA = "p135-heldout-pair2-v1"


def summarize(results: list[dict], expected: int) -> dict:
    rows: dict[str, dict[int, Measurement]] = {name: {} for name in STRATEGIES}
    for result in results:
        rows[result["strategy"]][result["case_number"]] = Measurement(
            result["status"] == "correct", Decimal(result["usd"]) if result["usd"] is not None else None,
            Decimal(result["router_usd"]) if result["router_usd"] is not None else None,
            result["latency_ms"], result["router_ms"], result["selected_strong"],
        )
    return paired_metrics(rows, expected)


async def run(rows: list[dict], lock: dict, families: Path, target: Path, budget: Decimal) -> int:
    provider = BoundProviders({key: _live_provider(arm) for key, arm in MODELS.items()})
    ledger = BudgetLedger(target / "budget_ledger.jsonl", budget)
    results, last_call = [], {}
    async with _make_openai_client(30) as client:
        estimators = {
            name: LearnedRouterClassifier.from_file(families / f"{name}.json", client=client,
                                                    expected_sha256=family["sha256"])
            for name, family in lock["families"].items() if family["config"]["kind"] in ("logistic", "knn")
        }
        with (target / "progress.jsonl").open("x", encoding="utf-8") as progress:
            for index, row in enumerate(rows, start=1):
                for strategy in STRATEGIES:
                    if ledger.exhausted:
                        break
                    try:
                        result = await evaluate(row, index, strategy, lock, estimators.get(strategy), ledger, provider,
                                                client, last_call, pair2_terms=generator_terms)
                    except BudgetExceededError:
                        break
                    results.append(result)
                    progress.write(json.dumps(result, ensure_ascii=False) + "\n")
                    progress.flush()
                    os.fsync(progress.fileno())
                if ledger.exhausted:
                    break
    summary = summarize(results, len(rows))
    write_new(target / "report.json", {
        "schema": REPORT_SCHEMA, "test_sha256": target.name, "automatic_cases": len(rows),
        "metrics": summary, "candidate": lock, "ledger": {k: str(v) for k, v in ledger.totals().items()},
        "overhead": {
            field: str(sum((Decimal(result[field]) for result in results if result[field] is not None), Decimal(0)))
            for field in ("error_retry_usd", "pending_usd")
        },
    })
    return int(ledger.exhausted or len(results) != len(rows) * len(STRATEGIES))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--sealed-test", required=True, type=Path)
    parser.add_argument("--expected-sha256", required=True)
    parser.add_argument("--budget-usd", required=True, type=Decimal)
    args = parser.parse_args(argv)
    try:
        current = candidate_lock(args.families)
        if current != json.loads(args.candidate_lock.read_bytes()):
            raise ValueError("Candidate differs from lock")
        if not args.budget_usd.is_finite() or args.budget_usd <= 0:
            raise ValueError("Budget must be positive and finite")
        rows = [row for row in load_sealed(args.sealed_test, args.expected_sha256) if row["grading"] in AUTO]
        if not rows:
            raise ValueError("No automatically graded cases")
        settings, config = get_settings(), ActiveRoutingSettings()
        for app in sorted({row["app_id"] for row in rows}):
            require_egress_app(app, settings, config)
        if not settings.openai_api_key.strip() or not settings.gemini_api_key.strip():
            raise ValueError("Missing provider configuration")
        target = claim(OUT, args.expected_sha256, current, len(rows))
        return asyncio.run(run(rows, current, args.families, target, args.budget_usd))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, SystemExit):
        # Keep provider payloads and sealed cases out of operator output.
        print("Dừng Pair 2 · kiểm tra khóa, dữ liệu niêm phong, egress, provider hoặc ngân sách.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
