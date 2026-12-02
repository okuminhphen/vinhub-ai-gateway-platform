"""Reproduce Pair 2 on Clean v2 dev and write a judge-free candidate lock."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
from collections import Counter, defaultdict
from dataclasses import asdict, replace
from decimal import Decimal
from itertools import product
from pathlib import Path

from dotenv import dotenv_values

from eval.compare_router_families import FAMILY_SCHEMA, LLM_THRESHOLDS, llm_profile
from eval.fit_router_v2 import (
    DEV_QUALITY_MARGIN,
    DIMENSIONS,
    EMBED_PRICE,
    KS,
    TAUS,
    Sample,
    grouped_folds,
    load_dev,
    predict,
    prompt_hash,
    train,
    write_json,
)
from eval.guarded import open_ledger
from eval.outcomes import Outcome, percentile, read_rows
from eval.reference_scoring import REFERENCE_SCORER_V2
from eval.router_pair2_metrics import Measurement, paired_metrics
from eval.run_clean_benchmark import (
    DEV_MAX_OUTPUT_TOKENS,
    GENERATORS,
    _regression_safe_text,
    _row_cost,
    run_generator_arm,
    score_deterministic,
)
from eval.run_router_comparison import require_egress_app
from src.config import get_settings
from src.services.active_gateway import ActiveRoutingSettings
from src.services.embedding_classifier import DEFAULT_EMBEDDING_MODEL
from src.services.learned_router import MODEL_SCHEMA, LearnedRouterClassifier
from src.services.prompt_routing import classify_prompt

CHEAP, STRONG = "gemini_flash_lite", "gpt54"
LUNA, NANO = "gpt6_luna", "gpt54_nano"
MODELS = {CHEAP: replace(GENERATORS[CHEAP], price_in=Decimal(".30"), price_out=Decimal("2.50")),
          STRONG: GENERATORS[STRONG]}
FAMILIES = ("rules_best", "llm_luna", "embedding_best")
DATASET = Path("eval/datasets/clean_v2/dev.jsonl")
MATRIX = Path("data/clean-v2-matrix-v2")
ARTIFACTS = Path("data/family-best-pair2")
LOCK = Path("data/heldout-candidate-pair2.json")
LOCK_SCHEMA = "p135-heldout-candidate-pair2-v1"
AUTO = ("json", "reference", "tool")
ZERO = Decimal(0)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generator_terms(key: str) -> tuple[tuple[Decimal, Decimal], int]:
    model = MODELS[key]
    return (model.price_in, model.price_out), DEV_MAX_OUTPUT_TOKENS


def automatic_dev(path: Path) -> list[dict]:
    return [case for case in load_dev(path) if case["grading"] in AUTO]


def answer_flash_lite(cases: list[dict], directory: Path) -> str:
    if not directory.resolve().is_relative_to(Path("data").resolve()):
        raise ValueError("Pair 2 dev responses must be stored in data/")
    settings, config = get_settings(), ActiveRoutingSettings()
    for app in sorted({case["app_id"] for case in cases}):
        require_egress_app(app, settings, config)
    target = directory / CHEAP
    ledger = open_ledger(target, Decimal(".05"))
    status = asyncio.run(run_generator_arm(MODELS[CHEAP], cases, target, ledger, save_dev_responses=True))
    print(json.dumps({"status": status, "ledger": ledger.totals()}, default=str))
    return status


def load_outcomes(
    cases: list[dict], directory: Path, arm: str,
) -> tuple[dict[str, Outcome], dict, dict[str, Decimal]]:
    path = directory / arm
    records = read_rows(path / f"answers_{arm}.jsonl")
    entries = defaultdict(list)
    pending = Counter()
    reserved = defaultdict(Decimal)
    if (path / "budget_ledger.jsonl").is_file():
        for item in open_ledger(path, None).call_entries():
            entries[item["case_id"]].append(Decimal(item["actual"] or item["amount"]))
            if item["actual"] is None:
                pending[item["case_id"]] += 1
                reserved[item["case_id"]] += Decimal(item["amount"])
    outcomes, grading = {}, {}
    for row in cases:
        cid, method = row["case_id"], row["grading"]
        info = grading.setdefault(method, Counter(expected=0, observed=0, scored=0, correct=0, length=0, text=0))
        info["expected"] += 1
        entry = records.get(cid)
        if not entry:
            continue
        info["observed"] += 1
        info["length"] += entry.get("finish_reason") == "length"
        response = entry.get("dev_response")
        info["text"] += isinstance(response, str)
        if entry["outcome"] == "egress_denied":
            continue
        if entry["outcome"] == "success":
            if method == "tool":
                verdict = entry.get("answer_pass")
            else:
                verdict = score_deterministic(row, response, reference_v2=True) if isinstance(response, str) else None
            if verdict is None:
                continue
            status = "correct" if verdict else "wrong"
            info["scored"] += 1
            info["correct"] += verdict
        elif entry.get("calls", 0):
            status = "provider_error"
        else:
            continue
        cost = sum(entries[cid], ZERO) if entries[cid] else _row_cost(MODELS[arm], entry)
        outcomes[cid] = Outcome(status, arm, cost, latency_ms=entry.get("latency_ms"))
    return outcomes, {"grading": grading, "pending_calls": sum(pending.values())}, reserved


def llm_config(model: str, threshold: float, medium: str = CHEAP) -> dict:
    return {"kind": "llm", **llm_profile(model), "confidence_threshold": threshold,
            "routes": {"easy": CHEAP, "medium": medium, "hard": STRONG}}


def llm_routes(config: dict, label: dict) -> bool:
    return (
        label["status"] != "ok" or label["latency_ms"] > config["timeout_ms"]
        or label["confidence"] < config["confidence_threshold"]
        or config["routes"][label["difficulty"]] == STRONG
    )


def _select(candidates: list[tuple], samples: list[Sample]) -> tuple[tuple, bool]:
    strong_correct = sum(sample.strong.status == "correct" for sample in samples)
    ranked = []
    for config, routes, costs, latencies in candidates:
        if not any(routes):
            continue
        chosen = [sample.strong if route else sample.cheap for sample, route in zip(samples, routes, strict=True)]
        correct = sum(row.status == "correct" for row in chosen)
        total = sum((a.generator_cost + b for a, b in zip(chosen, costs, strict=True)
                     if a.generator_cost is not None and b is not None), ZERO)
        missing = sum(a.generator_cost is None or b is None for a, b in zip(chosen, costs, strict=True))
        ranked.append((-correct, missing, total, config, routes, costs, latencies))
    if not ranked:
        raise ValueError("Every candidate routes 0% to strong")
    best = min(ranked, key=lambda item: item[:3])
    return best[3:], -best[0] - strong_correct >= -DEV_QUALITY_MARGIN * len(samples)


def _artifact(family: str, config: dict, samples: list[Sample]) -> dict:
    base = {"schema": FAMILY_SCHEMA, "family": family, "cheap": CHEAP, "strong": STRONG, "config": config}
    if config["kind"] in ("logistic", "knn"):
        k = config["k"]
        estimator = train([sample for sample in samples if sample.label is not None], k)
        base.update(schema=MODEL_SCHEMA, kind=config["kind"], threshold=config["threshold"],
                    parameters=asdict(estimator), embedding_model=DEFAULT_EMBEDDING_MODEL if k else None,
                    embedding_dimensions=DIMENSIONS if k else None)
    return base


def candidate_lock(directory: Path) -> dict:
    report = json.loads((directory / "report.json").read_bytes())
    if report["cohort"] != report["input_cases"] or report["input_cases"] == 0:
        raise ValueError("A Pair 2 lock requires the full dev cohort")
    if report["judge"] != "none" or report["reference_scorer"] != REFERENCE_SCORER_V2:
        raise ValueError("Pair 2 requires the reference-v2 scorer and no judge")
    families = {}
    for family in FAMILIES:
        if not report["passes_dev_margin"][family]:
            raise ValueError(f"{family} did not meet the dev quality margin")
        name = directory / f"{family}.json"
        item, digest = json.loads(name.read_bytes()), sha(name)
        config = item["config"]
        if (item["family"], item["cheap"], item["strong"]) != (family, CHEAP, STRONG):
            raise ValueError(f"Wrong generator pair in {family}")
        if report["selected"][family] != {"sha256": digest, "config": config}:
            raise ValueError(f"Artifact does not match dev selection: {family}")
        if family == "llm_luna":
            threshold, medium = config["confidence_threshold"], config["routes"]["medium"]
            if (item["schema"] != FAMILY_SCHEMA or threshold not in LLM_THRESHOLDS or medium not in MODELS
                    or config != llm_config(LUNA, threshold, medium)):
                raise ValueError("Unexpected Luna classifier configuration")
        else:
            kind = "logistic" if family == "rules_best" else "knn"
            k = config["k"]
            if (config["kind"] != kind or config["threshold"] not in TAUS
                    or (k is not None if kind == "logistic" else k not in KS)
                    or item["kind"] != kind or item["threshold"] != config["threshold"]
                    or (kind == "knn" and (item["parameters"]["k"] != k or item["embedding_dimensions"] != DIMENSIONS))):
                raise ValueError(f"Unexpected estimator configuration: {family}")
            LearnedRouterClassifier.from_file(name, client=object(), expected_sha256=digest)
        families[family] = {"sha256": digest, "config": config}
    return {
        "schema": LOCK_SCHEMA, "cheap": CHEAP, "strong": STRONG, "families": families,
        "generator_models": {key: value.model for key, value in MODELS.items()},
        "generator_prices": {key: list(map(str, generator_terms(key)[0])) for key in MODELS},
        "max_output_tokens": DEV_MAX_OUTPUT_TOKENS, "classifier_prod": llm_config(NANO, .70),
        "reference_scorer": REFERENCE_SCORER_V2, "judge": "none",
    }


def fit(cases: list[dict], matrix: Path, embedding_path: Path, h2: Path, out: Path) -> dict:
    cheap, cheap_info, cheap_reserved = load_outcomes(cases, matrix, CHEAP)
    strong, strong_info, strong_reserved = load_outcomes(cases, matrix, STRONG)
    embeddings = json.loads(embedding_path.read_bytes())
    labels = {key: read_rows(h2 / f"labels_{key}.jsonl") for key in (LUNA, NANO)}
    samples = []
    for row in cases:
        cid, prompt = row["case_id"], row["prompt"]
        if cid not in cheap or cid not in strong:
            continue
        record = embeddings[cid]
        if record["prompt_sha256"] != prompt_hash(prompt):
            raise ValueError("Cached embedding does not match dev prompt")
        template = f"{row['domain']}:{row['pilot_template']}" if row.get("pilot_template") else None
        samples.append(Sample(cid, row["lineage"], prompt, cheap[cid], strong[cid], template,
                              tuple(record["vector"]), record["tokens"]))
    folds = grouped_folds(samples)
    samples = [sample for fold in folds for sample in fold]
    n = len(samples)
    zero, local = [ZERO] * n, [0.] * n
    candidates = defaultdict(list)
    embedding_costs = [sample.embedding_tokens * EMBED_PRICE / 1_000_000 for sample in samples]
    embedding_latency = [embeddings[sample.case_id].get("latency_ms") for sample in samples]

    for k in (None, *KS):
        probabilities = []
        for index, validation in enumerate(folds):
            training = [sample for j, group in enumerate(folds) if index != j for sample in group
                        if sample.label is not None]
            estimator = train(training, k)
            probabilities.extend(predict(estimator, sample) for sample in validation)
        family, kind = ("embedding_best", "knn") if k else ("rules_best", "logistic")
        for threshold in TAUS:
            candidates[family].append((
                {"kind": kind, "threshold": threshold, "k": k}, [prob < threshold for prob in probabilities],
                embedding_costs if k else zero, embedding_latency if k else local,
            ))

    def classifier(model: str, config: dict):
        rows = [labels[model][sample.case_id] for sample in samples]
        return (config, [llm_routes(config, row) for row in rows],
                [Decimal(row["cost_usd"]) if row["cost_usd"] is not None else None for row in rows],
                [row["latency_ms"] for row in rows])

    for threshold, medium in product(LLM_THRESHOLDS, MODELS):
        candidates["llm_luna"].append(classifier(LUNA, llm_config(LUNA, threshold, medium)))
    choices = {family: _select(candidates[family], samples) for family in FAMILIES}
    selected = {family: result[0] for family, result in choices.items()}
    routing = {
        "fixed_cheap": (None, [False] * n, zero, local), "fixed_strong": (None, [True] * n, zero, local),
        "rules_only": (None, [(classify_prompt(_regression_safe_text(sample.text)).difficulty or "hard") == "hard"
                              for sample in samples], zero, local),
        "classifier_prod": classifier(NANO, llm_config(NANO, .70)), **selected,
    }
    observations, generation_latency, reserved_by_strategy = {}, {}, {}
    for name, (config, routes, costs, latencies) in routing.items():
        observations[name] = {}
        generator_times = []
        reserved_by_strategy[name] = ZERO
        for i, (sample, use, fee, latency) in enumerate(zip(samples, routes, costs, latencies, strict=True)):
            row = sample.strong if use else sample.cheap
            if row.latency_ms is not None:
                generator_times.append(row.latency_ms)
            if row.generator_cost is not None and fee is not None:
                reserved_by_strategy[name] += (strong_reserved if use else cheap_reserved)[sample.case_id]
                if config and config["kind"] == "llm" and not labels[config["classifier"]][sample.case_id]["usage_reported"]:
                    reserved_by_strategy[name] += fee
            observations[name][i] = Measurement(
                row.status == "correct", row.generator_cost + fee if row.generator_cost is not None and fee is not None
                else None, fee, row.latency_ms + latency if row.latency_ms is not None and latency is not None
                else None, latency, use,
            )
        generation_latency[name] = {
            "p50_ms": percentile(generator_times, .5), "p95_ms": percentile(generator_times, .95),
            "coverage": len(generator_times),
        }
    out.mkdir(parents=True, exist_ok=False)
    saved = {}
    for family, (config, *_) in selected.items():
        path = out / f"{family}.json"
        write_json(path, _artifact(family, config, samples))
        saved[family] = {"sha256": sha(path), "config": config}
    report = {
        "input_cases": len(cases), "cohort": n, "fold_sizes": list(map(len, folds)), "judge": "none",
        "reference_scorer": REFERENCE_SCORER_V2, "matrix": {CHEAP: cheap_info, STRONG: strong_info},
        "selected": saved, "passes_dev_margin": {family: result[1] for family, result in choices.items()},
        "generation_latency": generation_latency, "strategies": paired_metrics(observations, len(cases)),
        "reserved_by_strategy": {name: str(value) for name, value in reserved_by_strategy.items()},
    }
    write_json(out / "report.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    answers = commands.add_parser("answers")
    answers.add_argument("--dataset", type=Path, default=DATASET)
    answers.add_argument("--matrix", type=Path, default=MATRIX)
    answers.add_argument("--save-dev-responses", action="store_true", required=True)
    answers.add_argument("--dotenv", type=Path, default=Path(".env"))
    replay = commands.add_parser("fit")
    replay.add_argument("--dataset", type=Path, default=DATASET)
    replay.add_argument("--matrix", type=Path, default=MATRIX)
    replay.add_argument("--embeddings", type=Path, required=True)
    replay.add_argument("--h2", type=Path, required=True)
    replay.add_argument("--output", type=Path, default=ARTIFACTS)
    lock = commands.add_parser("lock")
    lock.add_argument("--families", type=Path, default=ARTIFACTS)
    lock.add_argument("--candidate-lock", type=Path, default=LOCK)
    args = parser.parse_args(argv)
    if args.command == "answers":
        env = dotenv_values(args.dotenv, encoding="utf-8-sig") if args.dotenv.is_file() else {}
        for key in ("GEMINI_API_KEY", "DATABASE_URL"):
            if env.get(key):
                os.environ[key] = env[key]
        get_settings.cache_clear()
        return int(answer_flash_lite(automatic_dev(args.dataset), args.matrix) != "completed")
    if args.command == "fit":
        fit(automatic_dev(args.dataset), args.matrix, args.embeddings, args.h2, args.output)
        return 0
    current = candidate_lock(args.families)
    write_json(args.candidate_lock, current)
    print(sha(args.candidate_lock))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
