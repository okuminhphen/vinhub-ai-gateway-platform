"""Measure live classifiers on the separate F05 classifier development corpus."""
import argparse
import asyncio
import hashlib
import json
import math
import os
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx
from openai import AsyncOpenAI, omit

from eval.guarded import BudgetedClassifier, open_ledger
from eval.routing_suite import ROOT, TASK_MAP, RoutingSuite
from eval.run_routing_eval import GROQ_CLASSIFIER_MODEL
from src.core.config import get_settings
from src.evaluation.live_execution import parse_external_egress_apps
from src.gateway.adapters.litellm_provider import GEMINI_ENDPOINT, GROQ_ENDPOINT, OPENAI_ENDPOINT
from src.gateway.prompt_classifier import (
    ClassifierOutputError,
    ClassifierPromptVersion,
    OpenAIPromptClassifier,
    load_classifier_prompt,
)
from src.gateway.prompt_routing import PromptRouter, classify_prompt
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot, ProviderCompletion

APP_ID = "app_qwen_classifier_fixture"
CONFIDENCE_THRESHOLD = 0.6
CLASSIFIER_TIMEOUT_MS = 4000


@dataclass(frozen=True)
class ClassifierProfile:
    artifact_prefix: str
    reasoning_effort: str
    max_output_tokens: int
    input_price: Decimal
    output_price: Decimal
    provider: str = "groq"
    base_url: str = GROQ_ENDPOINT


MODELS = {
    GROQ_CLASSIFIER_MODEL: ClassifierProfile("qwen", "none", 64, Decimal("0.80"), Decimal("4.00")),
    "openai/gpt-oss-20b": ClassifierProfile("gpt_oss", "low", 512, Decimal("0.075"), Decimal("0.30")),
    "gpt-5-nano-2025-08-07": ClassifierProfile(
        "gpt5_nano", "minimal", 256, Decimal("0.05"), Decimal("0.40"), "openai", OPENAI_ENDPOINT,
    ),
    # Baseline "nano v1" của handoff. Giá 0,20/1,25 là ước tính từ chi phí đo trong evidence, cần đối chiếu bảng giá OpenAI.
    "gpt-5.4-nano-2026-03-17": ClassifierProfile(
        "gpt54_nano", "none", 256, Decimal("0.20"), Decimal("1.25"), "openai", OPENAI_ENDPOINT,
    ),
    # Gemini qua endpoint tương thích OpenAI. Giá niêm yết Standard, token suy luận tính như output.
    "gemini-3.5-flash-lite": ClassifierProfile(
        "gemini_flash_lite", "minimal", 256, Decimal("0.30"), Decimal("2.50"), "gemini",
        f"{GEMINI_ENDPOINT}/openai/",
    ),
}


class ClassifierCapture(OpenAIPromptClassifier):
    def __init__(self, client: AsyncOpenAI, model: str, profile: ClassifierProfile,
                 prompt_version: ClassifierPromptVersion, prompt_override: str | None = None):
        super().__init__(
            client, model, reasoning_effort=profile.reasoning_effort, max_output_tokens=profile.max_output_tokens,
            prompt_version=prompt_version,
        )
        if prompt_override is not None:
            self.system_prompt = prompt_override
        self.result = None
        self.error = None

    async def classify(self, prompt):
        try:
            self.result = await super().classify(prompt)
        except Exception as error:
            self.error = ("invalid_json_or_labels" if isinstance(error, ClassifierOutputError)
                          else getattr(error, "status_code", None) or type(error).__name__)
            raise
        return self.result


class LocalCompletion:
    async def invoke(self, _model, _payload):
        return ProviderCompletion("classifier-only fixture")


def percentile(values, ratio):
    return sorted(values)[max(0, math.ceil(len(values) * ratio) - 1)] if values else None


def routing_counts(rows: list[dict]) -> dict[str, int]:
    """Estimate the primary route for the pilot policy, with uncertainty routed to hard."""
    hard = [row for row in rows if row["expected_difficulty"] == "hard"]
    confident = [row for row in rows if row["classifier_status"] == "success"]
    cheap = [row for row in confident if row["difficulty"] in {"easy", "medium"}]
    return {
        "expected_hard": len(hard),
        "hard_to_cheap": sum(row["expected_difficulty"] == "hard" for row in cheap),
        "nonhard_to_strong": len(rows) - len(hard) - sum(row["expected_difficulty"] != "hard" for row in cheap),
        "strong": len(rows) - len(cheap),
        "accepted_classifier_label": len(confident),
    }


async def run(
    prompt_version: ClassifierPromptVersion, retry_from: Path | None, output_root: Path, *,
    resume: Path | None = None, model: str = GROQ_CLASSIFIER_MODEL,
    prompt_override: str | None = None, selected_case_ids: frozenset[str] | None = None,
    min_interval_seconds: float = 2.2, budget_usd: Decimal,
) -> int:
    if APP_ID not in parse_external_egress_apps(os.environ.get("F01_EXTERNAL_EGRESS_APP_IDS", "")):
        raise SystemExit("The classifier fixture is outside the process egress allowlist")
    profile = MODELS[model]
    settings = get_settings()
    key = getattr(settings, f"{profile.provider}_api_key").strip()
    if not key:
        raise SystemExit(f"Set {profile.provider.upper()}_API_KEY to run this model")
    dataset_sha = hashlib.sha256((ROOT / "classifier.jsonl").read_bytes()).hexdigest()
    effective_prompt = prompt_override if prompt_override is not None else load_classifier_prompt(prompt_version)
    prompt_sha = hashlib.sha256(effective_prompt.encode()).hexdigest()
    corpus = RoutingSuite().classifier
    dataset_count = len(corpus)
    if selected_case_ids is not None:
        corpus = [case for case in corpus if case["id"] in selected_case_ids]
        if {case["id"] for case in corpus} != selected_case_ids or not corpus:
            raise SystemExit("The classifier sample must select known development cases")
    if retry_from:
        prior = json.loads((retry_from / "report.json").read_text(encoding="utf-8"))
        if (prior["model"], prior["dataset_sha256"], prior["system_prompt_sha256"]) != (model, dataset_sha, prompt_sha):
            raise SystemExit("Retry requires the same model, dataset and classifier prompt")
        previous = [json.loads(line) for line in (retry_from / "cases.jsonl").read_text(encoding="utf-8").splitlines()]
        pending = {row["id"] for row in previous if row["error"] in (429, 500, 502, 503, "APIConnectionError")
                   or row["classifier_status"] == "timeout"}
        corpus = [case for case in corpus if case["id"] in pending]
        if not corpus:
            print("No transient errors to retry")
            return 0
    # Sổ nằm ở thư mục cha của các lượt, nên retry và resume dùng chung một trần.
    previous_run = retry_from or resume
    ledger = open_ledger(previous_run.parent if previous_run else output_root, budget_usd)
    run_config = {
        "dataset_sha256": dataset_sha, "system_prompt_sha256": prompt_sha,
        "model": model, "confidence_threshold": CONFIDENCE_THRESHOLD, "timeout_ms": CLASSIFIER_TIMEOUT_MS,
        "case_ids": [case["id"] for case in corpus],
    }
    if prompt_override is not None:
        run_config["prompt_source"] = "experimental_override"
        run_config["min_interval_seconds"] = min_interval_seconds
    output = resume or output_root / f"{profile.artifact_prefix}_classifier_{uuid4().hex}"
    metadata_path = output / "run_config.json"
    rows_path = output / "cases.jsonl"
    start = datetime.now(UTC)
    rows, upstream, pause_until = [], {}, 0
    if resume:
        if (output / "report.json").exists():
            raise SystemExit("This run already finished. Use --retry-from for transient errors.")
        saved = json.loads(metadata_path.read_text(encoding="utf-8"))
        if saved["config"] != run_config:
            raise SystemExit("Cannot resume with a different prompt, dataset or case order.")
        start = datetime.fromisoformat(saved["started_at"])
        if rows_path.exists():
            rows = [json.loads(line) for line in rows_path.read_text(encoding="utf-8").splitlines()]
        if [row["id"] for row in rows] != run_config["case_ids"][:len(rows)]:
            raise SystemExit("Saved cases do not match the expected prefix.")
    else:
        output.mkdir(parents=True)
        metadata_path.write_text(
            json.dumps({"config": run_config, "started_at": start.isoformat()}, indent=2) + "\n", encoding="utf-8",
        )
    print(output, flush=True)
    if rows:
        print(f"Resuming after {len(rows)} saved cases", flush=True)

    async def capture(response):
        upstream.clear()
        for field in ("x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens", "x-ratelimit-limit-requests", "retry-after"):
            value = response.headers.get(field)
            if value is not None:
                upstream[field] = value

    http_client = httpx.AsyncClient(event_hooks={"response": [capture]}, trust_env=False, follow_redirects=False)
    async with AsyncOpenAI(api_key=key, base_url=profile.base_url, timeout=CLASSIFIER_TIMEOUT_MS / 1000, max_retries=0,
                           http_client=http_client,
                           default_headers={"OpenAI-Organization": omit, "OpenAI-Project": omit}) as client:
        classifier = ClassifierCapture(client, model, profile, prompt_version, prompt_override)
        models = (ModelCandidate("local", "local", False, 1000, 0),)
        routes = {difficulty: ("local",) for difficulty in ("easy", "medium", "hard")}
        policy = PolicySnapshot("classifier_fixture_v1", APP_ID, models, routes, "hard", 5000, 0,
                                use_rubric_on_classifier_failure=False)
        budgeted = BudgetedClassifier(classifier, ledger, (profile.input_price, profile.output_price), app_id=APP_ID)
        router = PromptRouter(providers={"local": LocalCompletion()}, policies={APP_ID: policy},
                              classifier=budgeted, confidence_threshold=CONFIDENCE_THRESHOLD,
                              classifier_timeout_ms=CLASSIFIER_TIMEOUT_MS)
        caller = CallerContext("synthetic_eval", "ai_engineer", frozenset({APP_ID}))
        for index, case in enumerate(corpus[len(rows):], len(rows) + 1):
            await asyncio.sleep(max(0, pause_until - time.monotonic()))
            began = time.monotonic()
            classifier.result = classifier.error = None
            upstream.clear()
            attempt = await router.route_prompt(caller, APP_ID, case["prompt"])
            if ledger.exhausted and classifier.result is None and classifier.error is None:
                print(f"Stopped at the budget ceiling before case {case['id']}", flush=True)
                break
            trace = router.traces.get(attempt.request_id)
            prediction = classifier.result
            usage = prediction.usage if prediction else None
            expected_task = TASK_MAP.get(case["task_type"], case["task_type"])
            row = {
                "id": case["id"], "expected_task": expected_task, "expected_difficulty": case["expected_difficulty"],
                "task": prediction.task_type if prediction else None,
                "difficulty": prediction.difficulty if prediction else None,
                "confidence": prediction.confidence if prediction else None,
                "rules_difficulty": classify_prompt(case["prompt"]).difficulty,
                "classifier_status": trace.classifier_status if trace else None,
                "error": classifier.error,
                "latency_ms": round(trace.classifier_ended_ms - trace.classifier_started_ms)
                if trace and trace.classifier_ended_ms is not None and trace.classifier_started_ms is not None else None,
                "usage": usage.model_dump(mode="json") if usage else None,
            }
            rows.append(row)
            with rows_path.open("a", encoding="utf-8") as saved:
                saved.write(json.dumps(row, ensure_ascii=False) + "\n")
            if index % 10 == 0 or index == len(corpus):
                print(f"{index}/{len(corpus)} checked; {sum(item['task'] is not None for item in rows)} valid", flush=True)
            limit = upstream.get("x-ratelimit-limit-tokens", "8000")
            tpm = int(limit) if limit.isdigit() and int(limit) > 0 else 8000
            tokens = usage.total_tokens if usage else 500
            # Groq reports the daily request limit in this header. OpenAI reports requests per minute.
            rpm_header = upstream.get("x-ratelimit-limit-requests", "")
            request_pause = min_interval_seconds
            if profile.provider == "openai" and rpm_header.isdigit() and int(rpm_header):
                request_pause = max(1.0, 60 / (int(rpm_header) * .92))
            pause_until = began + max(request_pause, tokens * 60 / (tpm * .88))
            remaining = upstream.get("x-ratelimit-remaining-tokens", "99999")
            if remaining.isdigit() and int(remaining) < 1400:
                # Keep enough room for a longer prompt when the shared rolling quota gets low.
                pause_until = max(pause_until, time.monotonic() + 12)
            retry_after = upstream.get("retry-after", "0")
            if classifier.error == 429:
                pause_until = max(pause_until, time.monotonic() + (int(retry_after) if retry_after.isdigit() else 30) + 1)
            if ledger.exhausted:
                print("Stopped at the budget ceiling", flush=True)
                break
            if classifier.error in (401, 403, 404):
                print(f"Stopped after provider HTTP {classifier.error}", flush=True)
                break

    valid = [row for row in rows if row["task"] is not None]
    durations = [row["latency_ms"] for row in rows if row["latency_ms"] is not None]
    used = [row["usage"] for row in rows if row["usage"]]
    prompt_tokens = sum(item["prompt_tokens"] for item in used)
    completion_tokens = sum(item["completion_tokens"] for item in used)
    report = {
        "source": "provider_live", "provider": profile.provider, "model": model,
        "prompt_version": prompt_version if prompt_override is None else "experimental_override", "started_at": start.isoformat(),
        "finished_at": datetime.now(UTC).isoformat(), "dataset_count": dataset_count, "selected": len(corpus),
        "evaluated": len(rows),
        "dataset_sha256": dataset_sha, "system_prompt_sha256": prompt_sha,
        "max_completion_tokens": classifier.max_output_tokens, "timeout_ms": CLASSIFIER_TIMEOUT_MS,
        "reasoning_effort": profile.reasoning_effort,
        "confidence_threshold": CONFIDENCE_THRESHOLD, "routing": routing_counts(rows),
        "valid": len(valid), "confident": sum(row["classifier_status"] == "success" for row in rows),
        "task_correct": sum(row["task"] == row["expected_task"] for row in valid),
        "difficulty_correct": sum(row["difficulty"] == row["expected_difficulty"] for row in valid),
        "both_correct": sum(row["task"] == row["expected_task"] and row["difficulty"] == row["expected_difficulty"]
                            for row in valid),
        "rules_difficulty_correct": sum(row["rules_difficulty"] == row["expected_difficulty"] for row in rows),
        "rules_abstained": sum(row["rules_difficulty"] is None for row in rows),
        "errors": Counter(str(row["error"]) for row in rows if row["error"] is not None),
        "statuses": Counter(row["classifier_status"] for row in rows),
        "p50_ms": percentile(durations, .5), "p95_ms": percentile(durations, .95),
        "budget": {key: str(value) for key, value in ledger.totals().items()} | {"limit_usd": str(ledger.limit)},
        "stopped_by_budget": ledger.exhausted,
        "usage_coverage": len(used), "input_tokens": prompt_tokens, "output_tokens": completion_tokens,
        "estimated_list_price_usd": str(
            (prompt_tokens * profile.input_price + completion_tokens * profile.output_price) / 1_000_000
        ),
    }
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report), flush=True)
    return int(len(rows) != len(corpus))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=tuple(MODELS), default=GROQ_CLASSIFIER_MODEL)
    parser.add_argument("--prompt-version", choices=("v1", "v2", "v3"), default="v1")
    continuation = parser.add_mutually_exclusive_group()
    continuation.add_argument("--retry-from", type=Path)
    continuation.add_argument("--resume", type=Path)
    parser.add_argument("--output-dir", type=Path, default=Path("eval/results/f05-pilot"))
    parser.add_argument("--budget-usd", type=Decimal, required=True, help="Ceiling shared by runs in one output directory")
    args = parser.parse_args(argv)
    return asyncio.run(run(args.prompt_version, args.retry_from, args.output_dir, resume=args.resume, model=args.model,
                           budget_usd=args.budget_usd))


if __name__ == "__main__":
    raise SystemExit(main())
