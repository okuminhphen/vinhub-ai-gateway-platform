"""So sánh ba họ router trên cùng ma trận dev Luna/GPT-5.4, không gọi generator."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
from dataclasses import asdict
from decimal import Decimal
from itertools import product
from pathlib import Path
from time import monotonic

from eval.fit_router_v2 import (
    DEV_QUALITY_MARGIN,
    EMBED_PRICE,
    KS,
    TAUS,
    cross_validate,
    grouped_folds,
    load_dev,
    load_samples,
    print_status,
    train,
    write_json,
)
from eval.guarded import BudgetedClassifier, BudgetExceededError, open_ledger, usage_cost
from eval.outcomes import append_row, bootstrap_diff, percentile, read_rows
from eval.provider_rate_limit import quota_exhausted, rate_limit_details
from eval.run_clean_benchmark import (
    CLASSIFIER_MODELS,
    GENERATORS,
    RegressionEgress,
    _make_openai_client,
    _regression_safe_text,
)
from eval.run_router_comparison import require_egress_app
from src.config import get_settings
from src.services.active_gateway import ActiveRoutingSettings
from src.services.embedding_classifier import DEFAULT_EMBEDDING_MODEL
from src.services.learned_router import MODEL_SCHEMA
from src.services.prompt_classifier import ClassifierOutputError, OpenAIPromptClassifier, load_classifier_prompt
from src.services.prompt_routing import classify_prompt

CHEAP, STRONG = "gpt6_luna", "gpt54"
FAMILIES = ("rules_best", "llm_best", "embedding_best")
FAMILY_SCHEMA = "p135-router-family-v1"
LLM_TIMEOUT_MS = 2500
LLM_TOKEN_LIMIT = 64
LLM_THRESHOLDS = tuple(i / 100 for i in range(50, 91, 5))


def llm_profile(key: str) -> dict:
    if key == CHEAP:
        arm = GENERATORS[key]
        model, prices = arm.model, (arm.price_in, arm.price_out)
    elif key == "gpt54_nano":
        spec = CLASSIFIER_MODELS[key]
        model, prices = spec.model, (spec.profile.input_price, spec.profile.output_price)
    else:
        raise ValueError("Classifier ngoài hai cấu hình dev đã duyệt")
    return {
        "classifier": key, "model": model,
        "prompt_version": "v4", "prompt_sha256": hashlib.sha256(load_classifier_prompt("v4").encode()).hexdigest(),
        "timeout_ms": LLM_TIMEOUT_MS, "max_output_tokens": LLM_TOKEN_LIMIT,
        "reasoning_effort": "none", "prices": list(map(str, prices)),
    }


def llm_classifier(client, profile: dict) -> OpenAIPromptClassifier:
    return OpenAIPromptClassifier(client, profile["model"], max_output_tokens=profile["max_output_tokens"],
                                  reasoning_effort=profile["reasoning_effort"], prompt_version=profile["prompt_version"])


async def collect(cases: list[dict], directory: Path, budget: Decimal) -> str:
    if not Decimal(0) < budget <= Decimal(".08"):
        raise ValueError("Trần hai classifier phải nằm trong (0, 0,08] USD")
    settings = get_settings()
    config = ActiveRoutingSettings()
    for app_id in sorted({row["app_id"] for row in cases}):
        require_egress_app(app_id, settings, config)
    ledger = open_ledger(directory, budget)
    async with _make_openai_client(10) as client:
        for model in ("gpt54_nano", CHEAP):
            profile = llm_profile(model)
            classifier = llm_classifier(client, profile)
            price = tuple(map(Decimal, profile["prices"]))
            path = directory / f"labels_{model}.jsonl"
            recorded = read_rows(path)
            consecutive_429 = 0
            for case in cases:
                case_id = case["case_id"]
                if case_id in recorded:
                    continue
                prompt = _regression_safe_text(case["prompt"])
                RegressionEgress(case["app_id"]).check(classifier.system_prompt, prompt)
                wrapped = BudgetedClassifier(classifier, ledger, price, case_id=case_id, model_key=model)
                started = monotonic()
                prediction, error, code, delay, usage = None, None, None, .10, None
                quota_stop = False
                try:
                    async with asyncio.timeout(LLM_TIMEOUT_MS / 1000):
                        prediction = await wrapped.classify(prompt)
                    usage = prediction.usage
                except BudgetExceededError:
                    return "budget_stopped"
                except ClassifierOutputError as exc:
                    error, usage = "invalid_schema", exc.usage
                except TimeoutError:
                    error = "timeout"
                except Exception as exc:
                    error = "provider_error"
                    code = getattr(exc, "status_code", None)
                    details = rate_limit_details(exc)
                    quota_stop = quota_exhausted(details) or details.get("code") == "billing_hard_limit_reached"
                    delay = max(1., details.get("retry_after_seconds", 0)) if code == 429 else delay
                elapsed = round((monotonic() - started) * 1000)
                if prediction is not None and elapsed > LLM_TIMEOUT_MS:
                    error, prediction = "timeout", None
                append_row(path, {
                    "case_id": case_id, "difficulty": prediction.difficulty if prediction else None,
                    "confidence": prediction.confidence if prediction else None,
                    "status": error or "ok", "http_status": code, "latency_ms": elapsed,
                    "cost_usd": str(usage_cost(usage, price)) if usage is not None else (
                        str(wrapped.reservation(prompt)) if wrapped.calls else None
                    ),
                    "usage_reported": usage is not None,
                })
                consecutive_429 = consecutive_429 + 1 if code == 429 else 0
                if quota_stop or code in (401, 403, 404) or consecutive_429 >= 3 or ledger.exhausted:
                    return "provider_stopped" if not ledger.exhausted else "budget_stopped"
                await asyncio.sleep(delay)
    return "completed"


def use_strong(config: dict, prompt: str, label: dict | None = None) -> bool:
    if config["kind"] == "rules":
        difficulty = classify_prompt(_regression_safe_text(prompt)).difficulty or "hard"
    elif config["kind"] == "llm":
        if (label is None or label["status"] != "ok" or label["latency_ms"] > config["timeout_ms"]
                or label["confidence"] < config["confidence_threshold"]):
            return True
        difficulty = label["difficulty"]
    else:
        raise ValueError("Cấu hình này cần estimator")
    return difficulty == "hard" or config["routes"][difficulty] == STRONG


def metrics(samples, strengths: list[bool], costs: list[Decimal | None], *, paired: bool = False) -> dict:
    chosen = [sample.strong if use else sample.cheap for sample, use in zip(samples, strengths, strict=True)]
    correct = [int(item.status == "correct") for item in chosen]
    cheap = [int(sample.cheap.status == "correct") for sample in samples]
    strong = [int(sample.strong.status == "correct") for sample in samples]
    complete_costs = [item.generator_cost + cost for item, cost in zip(chosen, costs, strict=True)
                      if item.generator_cost is not None and cost is not None]
    fixed = [sample.strong.generator_cost for sample in samples if sample.strong.generator_cost is not None]
    n = len(samples)
    complete = len(complete_costs) == n == len(fixed) and sum(fixed) > 0
    return {
        "correct": sum(correct), "pairs": n, "strong_share": sum(strengths) / n,
        "cost_usd": str(sum(complete_costs, Decimal(0))), "cost_cases": len(complete_costs),
        "router_cost_usd": str(sum((cost for cost in costs if cost is not None), Decimal(0))),
        "router_cost_cases": sum(cost is not None for cost in costs),
        "cost_ratio_to_strong": float(sum(complete_costs) / sum(fixed)) if complete else None,
        "passes_dev_margin": sum(correct) - sum(strong) >= -DEV_QUALITY_MARGIN * n,
        "delta_vs_cheap": (sum(correct) - sum(cheap)) / n,
        "bootstrap95_vs_cheap": list(bootstrap_diff(correct, cheap)) if paired else None,
    }


def select(rows: list[tuple]) -> tuple | None:
    feasible = [row for row in rows if row[1]["passes_dev_margin"] and row[1]["strong_share"] > 0
                and row[1]["cost_cases"] == row[1]["pairs"]]
    return min(feasible, key=lambda row: (-row[1]["correct"], Decimal(row[1]["cost_usd"])), default=None)


def fit(cases: list[dict], matrix: Path, embeddings: Path, out: Path, labels: Path, judge_version: str | None) -> dict:
    selected_cases = [case for case in cases if judge_version or case["grading"] != "rubric"]
    samples = [item for item in load_samples(selected_cases, matrix, CHEAP, STRONG, embeddings,
                                            reference_v2=True, judge_version=judge_version or "v1")
               if item.label is not None]
    if any(item.vector is None or item.embedding_tokens is None for item in samples):
        raise ValueError("Thiếu embedding hoặc usage trên ca đủ điểm")
    folds = grouped_folds(samples)
    samples = [item for fold in folds for item in fold]
    zero = [Decimal(0)] * len(samples)
    raw_labels = {model: read_rows(labels / f"labels_{model}.jsonl") for model in ("gpt54_nano", CHEAP)}
    diagnostics = {}
    for model, values in raw_labels.items():
        elapsed = [row["latency_ms"] for row in values.values()]
        diagnostics[model] = {
            "observed": len(values), "expected": len(cases),
            "p50_ms": percentile(elapsed, .5), "p95_ms": percentile(elapsed, .95),
            "timeout_or_over_2500": sum(row["status"] == "timeout" or row["latency_ms"] > LLM_TIMEOUT_MS
                                       for row in values.values()),
            "usage_reported": sum(row.get("usage_reported", False) for row in values.values()),
            "invalid_schema": sum(row["status"] == "invalid_schema" for row in values.values()),
            "provider_errors": sum(row["status"] == "provider_error" for row in values.values()),
        }

    rows = {name: [] for name in FAMILIES}

    def add(family, config, strengths, costs):
        rows[family].append((config, metrics(samples, strengths, costs), strengths, costs))

    for easy, medium in product((CHEAP, STRONG), repeat=2):
        config = {"kind": "rules", "routes": {"easy": easy, "medium": medium, "hard": STRONG}}
        add("rules_best", config, [use_strong(config, sample.text) for sample in samples], zero)
    embeddings_cost = [sample.embedding_tokens * EMBED_PRICE / 1_000_000 for sample in samples]
    for k in (None, *KS):
        probabilities = [prob for _, prob in cross_validate(folds, k)]
        family, kind = ("embedding_best", "knn") if k else ("rules_best", "logistic")
        for threshold in TAUS:
            add(family, {"kind": kind, "threshold": threshold, "k": k},
                [prob < threshold for prob in probabilities], embeddings_cost if k else zero)
    for model, values in raw_labels.items():
        if set(values) != {case["case_id"] for case in cases}:
            continue
        costs = [Decimal(value) if (value := values[sample.case_id]["cost_usd"]) is not None else None
                 for sample in samples]
        for threshold, medium in product(LLM_THRESHOLDS, (CHEAP, STRONG)):
            config = {"kind": "llm", **llm_profile(model), "confidence_threshold": threshold,
                      "routes": {"easy": CHEAP, "medium": medium, "hard": STRONG}}
            add("llm_best", config, [use_strong(config, sample.text, values[sample.case_id]) for sample in samples], costs)

    out.mkdir(parents=True, exist_ok=True)
    oracle = []
    for case in samples:
        if case.cheap.status == case.strong.status:
            oracle.append(case.cheap.generator_cost is not None and case.strong.generator_cost is not None
                          and case.strong.generator_cost < case.cheap.generator_cost)
        else:
            oracle.append(case.strong.status == "correct")
    report = {
        "input_cases": len(selected_cases), "paired_cases": len(samples), "fold_sizes": list(map(len, folds)),
        "judge_version": judge_version, "quality_margin": str(DEV_QUALITY_MARGIN), "classifiers": diagnostics,
        "fixed_cheap": metrics(samples, [False] * len(samples), zero, paired=True),
        "fixed_strong": metrics(samples, [True] * len(samples), zero, paired=True),
        "oracle": metrics(samples, oracle, zero, paired=True),
        "families": {},
    }
    for family, candidates in rows.items():
        best = select(candidates)
        item = {"candidates": len(candidates), "selected": None}
        if best is not None:
            config, _, strengths, costs = best
            blob = {"schema": FAMILY_SCHEMA, "family": family, "cheap": CHEAP, "strong": STRONG, "config": config}
            if config["kind"] in ("logistic", "knn"):
                estimator = train(samples, config["k"])
                blob.update({
                    "schema": MODEL_SCHEMA, "kind": config["kind"], "threshold": config["threshold"],
                    "parameters": asdict(estimator), "embedding_model": DEFAULT_EMBEDDING_MODEL if config["k"] else None,
                    "embedding_dimensions": len(estimator.vectors[0]) if config["k"] else None,
                })
            path = out / f"{family}.json"
            write_json(path, blob)
            item["selected"] = {
                "config": config, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                **metrics(samples, strengths, costs, paired=True),
            }
        report["families"][family] = item
    write_json(out / "report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("classify", "fit"))
    parser.add_argument("--dataset", type=Path, default=Path("eval/datasets/clean_v2/dev.jsonl"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--matrix", type=Path)
    parser.add_argument("--embeddings", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument("--calibration", type=Path)
    parser.add_argument("--budget", type=Decimal, default=Decimal(".08"))
    args = parser.parse_args(argv)
    try:
        if not args.output.resolve().is_relative_to(Path("data").resolve()):
            raise ValueError("Kết quả nghiên cứu phải nằm trong data/")
        rows = load_dev(args.dataset)
        if args.stage == "classify":
            status = asyncio.run(collect(rows, args.output, args.budget))
            print_status(status)
            return int(status != "completed")
        if not all((args.matrix, args.embeddings, args.labels)):
            parser.error("fit cần --matrix, --embeddings và --labels")
        version = None
        if args.calibration:
            from eval.calibrate_router_judge import approved_v3_calibration

            _, version = approved_v3_calibration(args.calibration)
        fit(rows, args.matrix, args.embeddings, args.output, args.labels, version)
        print_status(f"Đã ghi {args.output / 'report.json'}")
        return 0
    except (ValueError, OSError, KeyError) as exc:
        print_status(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
