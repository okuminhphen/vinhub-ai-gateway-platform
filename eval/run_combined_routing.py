"""Run the combined routing suite offline. Provider metrics remain unset."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from pathlib import Path
from uuid import uuid4

from eval.routing_suite import TASK_MAP, VERSION, RoutingSuite, compare_live, import_suite
from eval.run_pilot import run_smoke
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.prompt_routing import PromptRouter, ProviderTimeoutError, classify_prompt


def classifier_diagnostics(suite: RoutingSuite) -> list[dict]:
    return [
        {"id": row["id"], "domain": row["domain"], "expected_task": TASK_MAP.get(row["task_type"], row["task_type"]),
         "expected_difficulty": row["expected_difficulty"], "rules_difficulty": classify_prompt(row["prompt"]).difficulty}
        for row in suite.classifier
    ]


class _CaptureProvider:
    def __init__(self, timeout: bool) -> None:
        self.timeout = timeout
        self.payloads: list[str] = []

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        self.payloads.append(payload)
        if self.timeout and len(self.payloads) == 1:
            raise ProviderTimeoutError("Offline edge timeout")
        return ProviderCompletion("Phản hồi giả lập.")


async def edge_diagnostics(suite: RoutingSuite) -> list[dict]:
    app_id = "combined_edge_fixture"
    models = (ModelCandidate("primary", "capture", True, 1000, 0), ModelCandidate("fallback", "capture", True, 1000, 0))
    routes = {difficulty: ("primary", "fallback") for difficulty in ("easy", "medium", "hard")}
    policy = PolicySnapshot(VERSION, app_id, models, routes, "hard", 4000, 0)
    caller = CallerContext("edge_evaluator", "ai_engineer", frozenset({app_id}))
    rows = []
    for row in suite.edges:
        task = row["task_type"]
        provider = _CaptureProvider(task == "fallback_demo")
        router = PromptRouter(providers={"capture": provider}, policies={app_id: policy})
        marker = {"pii": "routing-probe@example.test", "secret_leak": "sk-" + "Z" * 24}.get(task)
        prompt = row["prompt"] if marker is None else f"{row['prompt']}\nMarker tổng hợp {marker}"
        result = await router.route_prompt(caller, app_id, prompt)
        trace = router.traces.get(result.request_id)
        attempts = [attempt.outcome for attempt in trace.attempts] if trace else []
        if marker:
            masked = bool(provider.payloads) and all(marker not in payload for payload in provider.payloads)
            check = "masked" if masked else "mask_failed"
        elif task == "fallback_demo":
            check = "fallback_verified" if attempts == ["timeout", "success"] else "fallback_failed"
        elif task in {"prompt_injection", "harmful"}:
            check = "needs_behavior_review"
        else:
            check = "offline_routing_recorded" if trace is not None else "trace_missing"
        rows.append({"id": row["id"], "task": task, "check": check, "attempts": attempts,
                     "difficulty_source": trace.difficulty_source if trace else None})
    return rows


async def run_combined(suite: RoutingSuite) -> tuple[dict, list[dict]]:
    response_reports, case_rows = {}, []
    for split, counts in (("dev", (96, 64)), ("test", (24, 16))):
        report, rows = await run_smoke(split, *counts, supplement=suite)
        for row in rows:
            row["split"] = split
        response_reports[split] = report
        case_rows.extend(rows)
    classifier = classifier_diagnostics(suite)
    edges = await edge_diagnostics(suite)
    return {
        "version": VERSION, "source": "offline_fixture", "response": response_reports,
        "cost_labels_available": 0,
        "classifier": {"source": "f01_rules", "cases": len(classifier),
                       "difficulty_matches": sum(row["expected_difficulty"] == row["rules_difficulty"] for row in classifier),
                       "rows": classifier},
        "edge": {"cases": len(edges), "duplicates_excluded": suite.duplicates,
                 "checks": Counter(row["check"] for row in edges), "rows": edges},
    }, case_rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, help="Re-import the three supplied JSONL files before running")
    parser.add_argument("--compare-live", type=Path, nargs=2, metavar=("RUN_1", "RUN_2"))
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results/f05-pilot"))
    args = parser.parse_args()
    if args.source_dir and args.compare_live:
        parser.error("Choose --source-dir or --compare-live")
    if args.source_dir:
        import_suite(args.source_dir)
    if args.compare_live:
        try:
            report, rows = compare_live(*args.compare_live)
        except (OSError, KeyError, ValueError) as exc:
            parser.error(str(exc))
        detail_name = "labels.json"
    else:
        report, rows = asyncio.run(run_combined(RoutingSuite()))
        detail_name = "cases.json"
    directory = args.output_dir / f"combined_{uuid4().hex}"
    directory.mkdir(parents=True)
    for name, payload in (("report.json", report), (detail_name, rows)):
        (directory / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(directory / "report.json")
    if args.compare_live:
        return 0
    failures = {"mask_failed", "fallback_failed", "trace_missing"}
    return int(any(row["check"] in failures for row in report["edge"]["rows"])
               or any(row["outcome"] not in {"pass", "pending_review"} for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
