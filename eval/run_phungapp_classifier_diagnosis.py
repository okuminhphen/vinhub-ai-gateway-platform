"""Chẩn đoán classifier F01 chỉ trên dev PhungAPP, với provider tạo câu trả lời giả lập."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from openai import AsyncOpenAI

from eval.guarded import BudgetedClassifier, open_ledger, usage_cost
from src.core.config import Settings
from src.core.db import open_postgres
from src.gateway.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    resolve_classifier_api_key,
)
from src.gateway.prompt_classifier import TASK_TYPES, OpenAIPromptClassifier
from src.gateway.prompt_routing import InMemoryTraceStore, PromptRouter
from src.models.evaluation import DatasetVersion
from src.models.f02 import ChatMessage
from src.models.routing import DIFFICULTIES, CallerContext, Difficulty, ProviderCompletion
from src.observability.service import InMemoryTraceStore as RequestTraceStore
from src.policy.adapters.postgres_store import read_candidate_snapshot
from src.policy.local_catalog import OPENAI_BASE_URL

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "data/evaluation/phungapp"
PRICE = (Decimal("0.20"), Decimal("1.25"))
APPROVED_FINGERPRINT = "43849fc71197a44a058d5764538f593f7dbe9e82a0fb681d858b0d3480ccb7f8"
ARMS = (
    ("v4_none_64", False, "none", 64),
    ("v5_none_64", True, "none", 64),
    ("v4_none_128", False, "none", 128),
    ("v4_low_128", False, "low", 128),
)


@dataclass(frozen=True)
class Sample:
    dataset: str
    case_id: str
    difficulty: Difficulty
    messages: tuple[ChatMessage, ...]


class StubGenerator:
    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        return ProviderCompletion("Kết quả giả lập chẩn đoán tuyến.")


def load_dev(database_url: str) -> tuple[list[Sample], str, str]:
    with open_postgres(database_url) as connection:
        row = connection.execute(
            "SELECT payload FROM f05_datasets WHERE dataset_id = 'phungapp_it_helpdesk' "
            "AND version = 'dev_phungapp_v4' AND kind = 'development' AND status = 'published'",
        ).fetchone()
        policies = connection.execute(
            "SELECT policy_id FROM routing_policy_versions WHERE version = 'policy_v18' "
            "AND NOT (snapshot_config ? 'local_demo')",
        ).fetchall()
    if row is None or len(policies) != 1:
        raise RuntimeError("Cần một tập dev PhungAPP đã công bố và đúng một snapshot v18")
    dataset = DatasetVersion.model_validate(row["payload"])
    app_ids = {case.application_id for case in dataset.cases}
    if len(app_ids) != 1 or any(case.difficulty is None for case in dataset.cases):
        raise RuntimeError("Tập dev cần đúng một app và có nhãn cho tất cả ca")
    samples = [
        Sample("dev_phungapp_v4", case.case_id, case.difficulty,
               tuple(ChatMessage(role=message.role, content=message.content) for message in case.messages))
        for case in dataset.cases
    ]
    with (ROOT / "eval/datasets/clean_v1/dev.jsonl").open(encoding="utf-8") as source:
        for line in source:
            case = json.loads(line)
            if case["split"] == "dev" and case["app_id"] == "pilot_it_helpdesk":
                samples.append(Sample("clean_v1_it_helpdesk_dev", case["case_id"], case["difficulty"],
                                      (ChatMessage(role="user", content=case["prompt"]),)))
    return samples, app_ids.pop(), policies[0]["policy_id"]


def summarize(rows: list[dict]) -> dict:
    confusion = {
        label: dict(Counter(row["predicted"] or "missing" for row in rows if row["label"] == label))
        for label in DIFFICULTIES
    }
    return {
        "cases": len(rows),
        "confusion": confusion,
        "classifier_status": dict(Counter(row["classifier_status"] for row in rows)),
        "errors": dict(Counter(row["error_code"] for row in rows if row["error_code"] is not None)),
        "confidence": dict(Counter(
            "missing" if (score := row["confidence"]) is None else
            "<0.50" if score < .50 else "0.50–0.59" if score < .60 else "0.60–0.69" if score < .70 else "≥0.70"
            for row in rows
        )),
        "forced_hard_low_confidence": sum(row["source"] == "llm_low_confidence" and row["difficulty"] == "hard"
                                          for row in rows),
        "usage_coverage": sum(row["cost_usd"] is not None for row in rows),
        "observed_usd": str(sum((Decimal(row["cost_usd"]) for row in rows if row["cost_usd"] is not None), Decimal(0))),
        "variants": {
            name: {
                "correct_by_label": {
                    label: sum(row["label"] == label and row["variants"][name]["difficulty"] == label for row in rows)
                    for label in DIFFICULTIES
                },
                "selected_models": dict(Counter(row["variants"][name]["selected_model"] for row in rows)),
            }
            for name in rows[0]["variants"]
        },
    }


async def run(args: argparse.Namespace) -> None:
    output = args.output_dir.resolve()
    if not output.is_relative_to(OUTPUT_ROOT.resolve()) or output == OUTPUT_ROOT.resolve():
        raise ValueError("Thư mục kết quả phải nằm trong data/evaluation/phungapp/")
    if not args.budget.is_finite() or not Decimal(0) < args.budget <= Decimal("0.50"):
        raise ValueError("Trần chi phí phải lớn hơn 0 và không quá 0,50 USD")
    settings = Settings(_env_file=args.env_file)
    if settings.app_env != "development":
        raise ValueError("Chẩn đoán chỉ dùng môi trường development")
    config = ActiveRoutingSettings(
        _env_file=args.env_file, classifier_model="gpt-5.4-nano-2026-03-17",
        classifier_prompt_version="v4", classifier_price_in=PRICE[0], classifier_price_out=PRICE[1],
        confidence_threshold=.70, classifier_timeout_ms=2500, attempt_timeout_ms=4500, request_timeout_ms=12000,
        default_output_tokens=256, max_input_tokens=2048, max_output_tokens=1024,
        max_cost_usd=Decimal(".01"), generator_reasoning_effort="none",
    )
    if config.fingerprint(classifier_available=True, environment=settings.app_env) != APPROVED_FINGERPRINT:
        raise RuntimeError("Fingerprint local không khớp cấu hình F01 đã duyệt")
    samples, app_id, policy_id = load_dev(settings.database_url)
    snapshot = read_candidate_snapshot(settings.database_url, policy_id, "policy_v18")
    if snapshot is None or snapshot.snapshot.application_id != app_id:
        raise RuntimeError("Không tìm thấy snapshot v18 theo app dev")
    key = resolve_classifier_api_key(settings, config)
    if not key:
        raise RuntimeError("Thiếu thông tin xác thực classifier trong môi trường development")
    output.mkdir(parents=True)
    ledger = open_ledger(output, args.budget)
    rows = []
    identity = CallerContext("f01_dev_diagnostics", "ai_engineer", frozenset({app_id}))
    traces = InMemoryTraceStore()
    v5_prompt = (ROOT / "prompts/prompt_classifier_v5.md").read_text(encoding="utf-8")
    async with AsyncOpenAI(api_key=key, base_url=OPENAI_BASE_URL, max_retries=0, timeout=2.5) as client:
        for arm, use_v5, reasoning, tokens in ARMS:
            inner = OpenAIPromptClassifier(client, config.classifier_model, max_output_tokens=tokens,
                                           reasoning_effort=reasoning, prompt_version="v4")
            if use_v5:
                inner.system_prompt = v5_prompt.replace("{{task_types}}", ", ".join(TASK_TYPES))
            gateway = ActivePolicyGateway(settings, config, RequestTraceStore(), classifier=inner)
            for sample in samples:
                messages = list(sample.messages)
                prompt = next(message.content for message in reversed(messages) if message.role == "user")
                policy = gateway.bind_snapshot(snapshot, app_id, messages, datetime.now(UTC)).policy
                if not policy.allow_external_egress or any(not policy.route_for(label) for label in DIFFICULTIES):
                    raise RuntimeError("Chẩn đoán yêu cầu app có quyền egress và đủ ba tuyến đã ghim")
                classifier = BudgetedClassifier(inner, ledger, PRICE, arm=arm, dataset=sample.dataset,
                                                case_id=sample.case_id)
                router = PromptRouter(
                    policies={app_id: policy}, providers={model.provider_id: StubGenerator() for model in policy.models},
                    classifier=classifier, confidence_threshold=.70, classifier_timeout_ms=2500, traces=traces,
                )
                result = await router.route_prompt(identity, app_id, prompt, messages=sample.messages)
                trace = router.read_trace(identity, app_id, result.request_id)
                if ledger.exhausted:
                    raise RuntimeError("Sổ ngân sách yêu cầu dừng các lượt gọi tiếp theo")
                predicted = trace.classifier_predicted_difficulty
                variants = {}
                for label, threshold, uncertain in (
                    ("0.70_hard", .70, "hard"), ("0.60_hard", .60, "hard"),
                    ("0.50_hard", .50, "hard"), ("0.70_medium", .70, "medium"),
                ):
                    accepted = predicted is not None and trace.confidence is not None and trace.confidence >= threshold
                    effective = predicted if accepted else uncertain
                    route = policy.route_for(effective, trace.task_type if accepted else None)
                    variants[label] = {"difficulty": effective, "selected_model": route[0] if route else None}
                row = {
                    "dataset": sample.dataset, "case_id": sample.case_id, "arm": arm, "label": sample.difficulty,
                    "predicted": predicted, "task_type": trace.task_type, "confidence": trace.confidence,
                    "difficulty": trace.difficulty, "source": trace.difficulty_source,
                    "selected_model": trace.selected_route[0] if trace.selected_route else None,
                    "classifier_status": trace.classifier_status, "error_code": trace.classifier_error_code,
                    "usage": trace.classifier_usage.model_dump() if trace.classifier_usage else None,
                    "cost_usd": str(usage_cost(trace.classifier_usage, PRICE)) if trace.classifier_usage else None,
                    "variants": variants,
                }
                with (output / "progress.jsonl").open("a", encoding="utf-8") as progress:
                    progress.write(json.dumps(row, ensure_ascii=False) + "\n")
                    progress.flush()
                    os.fsync(progress.fileno())
                rows.append(row)
    report = {
        "groups": {
            f"{arm}/{dataset}": summarize([row for row in rows if row["arm"] == arm
                                          and (dataset == "combined" or row["dataset"] == dataset)])
            for arm, *_ in ARMS for dataset in ("combined", "dev_phungapp_v4", "clean_v1_it_helpdesk_dev")
        },
        "budget": ledger.totals(),
    }
    (output / "summary.json").write_text(json.dumps(report, default=str, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--budget", type=Decimal, default=Decimal("0.50"))
    asyncio.run(run(parser.parse_args()))
