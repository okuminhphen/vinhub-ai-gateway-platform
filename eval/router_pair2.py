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
from fractions import Fraction
from itertools import product
from pathlib import Path

from dotenv import dotenv_values

from eval.compare_router_families import FAMILY_SCHEMA, LLM_THRESHOLDS, llm_profile
from eval.fit_router_v2 import (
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
from eval.guarded import BudgetLedger, open_ledger
from eval.outcomes import Outcome, percentile, read_rows
from eval.reference_scoring import REFERENCE_SCORER_V2
from eval.router_pair2_metrics import Measurement, oracle_choice, paired_metrics
from eval.router_pair2_selection import (
    SELECTION_RULE,
    SELECTION_STATUSES,
    CurvePoint,
    eligible,
    pareto,
    passes_gate,
    select,
)
from eval.run_clean_benchmark import (
    DEV_MAX_OUTPUT_TOKENS,
    GENERATORS,
    _regression_safe_text,
    _row_cost,
    run_generator_arm,
    score_deterministic,
)
from eval.run_router_comparison import require_egress_app
from src.core.config import get_settings
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.embedding_classifier import DEFAULT_EMBEDDING_MODEL
from src.gateway.learned_router import MODEL_SCHEMA, LearnedRouterClassifier
from src.gateway.prompt_routing import classify_prompt

CHEAP, STRONG = "gemini_flash_lite", "gpt54"
LUNA, NANO = "gpt6_luna", "gpt54_nano"
MODELS = {key: GENERATORS[key] for key in (CHEAP, STRONG)}
HISTORICAL_FLASH_LITE = replace(MODELS[CHEAP], price_in=Decimal("0.10"), price_out=Decimal("0.40"))
FAMILIES = ("rules_best", "llm_luna", "embedding_best")
DATASET = Path("eval/datasets/clean_v2/dev.jsonl")
MATRIX = Path("data/clean-v2-matrix-v2")
ARTIFACTS = Path("data/family-best-pair2")
LOCK = Path("data/heldout-candidate-pair2.json")
LOCK_SCHEMA = "p135-heldout-candidate-pair2-v2"
FOLLOWUP_LEDGER = "pair2-followup-ledger.jsonl"
EMBEDDING_SAMPLES = "pair2-embedding-samples.jsonl"
GEMINI_USAGE = "pair2-gemini-usage.jsonl"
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
    reserved, settled = defaultdict(Decimal), defaultdict(Decimal)
    ledger_entries = []
    if (path / "budget_ledger.jsonl").is_file():
        ledger_entries.extend(open_ledger(path, None).call_entries())
    if (directory / FOLLOWUP_LEDGER).is_file() and arm == CHEAP:
        ledger_entries.extend(item for item in BudgetLedger(directory / FOLLOWUP_LEDGER, None).call_entries()
                              if item["kind"] == "generation")
    for item in ledger_entries:
        cid = item["case_id"]
        entries[cid].append(Decimal(item["actual"] or item["amount"]))
        if item["actual"] is None:
            pending[cid] += 1
            reserved[cid] += Decimal(item["amount"])
        else:
            settled[cid] += Decimal(item["actual"])
    outcomes, grading, old_cost = {}, {}, {}
    for row in cases:
        cid, method = row["case_id"], row["grading"]
        info = grading.setdefault(method, Counter(expected=0, observed=0, scored=0, correct=0, length=0,
                                                 text=0, errors=0))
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
            info["errors"] += 1
        else:
            continue
        cost = _row_cost(MODELS[arm], entry) if status != "provider_error" else ZERO
        old_cost[cid] = sum(entries[cid], ZERO) if entries[cid] else _row_cost(MODELS[arm], entry)
        outcomes[cid] = Outcome(status, arm, cost, latency_ms=entry.get("latency_ms"))
    ids = {case["case_id"] for case in cases}
    costs = {
        "pending_calls": sum(pending[cid] for cid in ids),
        "pending_usd": str(sum((reserved[cid] for cid in ids), ZERO)),
        "error_retry_usd": str(sum(
            (settled[cid] - (outcomes[cid].generator_cost or ZERO)
             for cid in ids & settled.keys() & outcomes.keys()), ZERO,
        )),
    }
    return outcomes, {"grading": grading, **costs}, old_cost


def historical_comparison(cases: list[dict], matrix: Path, historical: Path) -> dict:
    current = read_rows(matrix / CHEAP / f"answers_{CHEAP}.jsonl")
    prior = read_rows(historical)
    prices = {"pair2_usd": MODELS[CHEAP], "dec01_usd": HISTORICAL_FLASH_LITE, "dec01_repriced_usd": MODELS[CHEAP]}
    comparison = {}
    for method in AUTO:
        same = [case["case_id"] for case in cases if case["grading"] == method
                and all(rows.get(case["case_id"], {}).get("outcome") == "success" for rows in (current, prior))]
        amounts = {}
        for name, model in prices.items():
            source = current if name == "pair2_usd" else prior
            values = [_row_cost(model, source[cid]) for cid in same]
            amounts[name] = str(sum(values, ZERO) / len(values)) if values and None not in values else None
        comparison[method] = {"matched": len(same), **amounts}
    return comparison


def llm_config(model: str, threshold: float, medium: str = CHEAP) -> dict:
    return {"kind": "llm", **llm_profile(model), "confidence_threshold": threshold,
            "routes": {"easy": CHEAP, "medium": medium, "hard": STRONG}}


def llm_routes(config: dict, label: dict) -> bool:
    return (
        label["status"] != "ok" or label["latency_ms"] > config["timeout_ms"]
        or label["confidence"] < config["confidence_threshold"]
        or config["routes"][label["difficulty"]] == STRONG
    )


def _point(samples: list[Sample], routes: list[bool], fees: list[Decimal | None]) -> CurvePoint:
    chosen = [sample.strong if route else sample.cheap for sample, route in zip(samples, routes, strict=True)]
    costs = [row.generator_cost + fee if row.generator_cost is not None and fee is not None else None
             for row, fee in zip(chosen, fees, strict=True)]
    return CurvePoint(Fraction(sum(row.status == "correct" for row in chosen)),
                      None if None in costs else Fraction(sum(costs, ZERO)),
                      Fraction(sum(routes), len(samples)))


def _scaled(value: Fraction | None, scale: int = 1) -> str | None:
    return str(Decimal(value.numerator) * scale / Decimal(value.denominator)) if value is not None else None


def _curve_rows(points: dict, choices: dict, baselines: dict, strong: CurvePoint, count: int) -> list[dict]:
    # Compare practical strategies separately from the retrospective Oracle.
    entries = [(family, config, point, index == choices[family][0], own_front)
               for family, configs in points.items()
               for index, ((config, point), own_front) in enumerate(zip(
                   configs, pareto([point for _, point in configs]), strict=True,
               ))]
    entries.extend((name, {}, point, False, None) for name, point in baselines.items())
    curve = [entry[2] for entry in entries]
    practical = pareto([entry[2] for entry in entries if entry[0] != "oracle"])
    practical_iter = iter(practical)
    return [
        {
            "strategy": name,
            "threshold": config.get("threshold", config.get("confidence_threshold")),
            "k": config.get("k"),
            "medium": config.get("routes", {}).get("medium"),
            "cases": count,
            "correct": _scaled(point.correct),
            "strong_share_pct": _scaled(point.strong_share, 100),
            "accuracy_pct": _scaled(point.correct / count, 100),
            "cost_usd": _scaled(point.cost),
            "cost_pct_strong": _scaled(point.cost / strong.cost, 100)
            if point.cost is not None and strong.cost else None,
            "g_core": passes_gate(point, strong, count, 5, 70),
            "eligible_n1": name in points and eligible(point, strong, count),
            "selected_n1": selected,
            "selection_status": choices[name][1] if selected else None,
            "pareto_family": own_front,
            "pareto_practical": next(practical_iter) if name != "oracle" else None,
            "pareto_all": global_front,
        }
        for (name, config, point, selected, own_front), global_front in zip(entries, pareto(curve), strict=True)
    ]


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
    if report.get("selection_rule") != SELECTION_RULE:
        raise ValueError("Pair 2 lock requires the N1 selection rule")
    families = {}
    for family in FAMILIES:
        name = directory / f"{family}.json"
        item, digest = json.loads(name.read_bytes()), sha(name)
        config = item["config"]
        if (item["family"], item["cheap"], item["strong"]) != (family, CHEAP, STRONG):
            raise ValueError(f"Wrong generator pair in {family}")
        selected = report["selected"][family]
        if selected["sha256"] != digest or selected["config"] != config:
            raise ValueError(f"Artifact does not match dev selection: {family}")
        selection_status = selected["selection_status"]
        if selection_status not in SELECTION_STATUSES:
            raise ValueError(f"Unexpected selection status: {family}")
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
        families[family] = {"sha256": digest, "config": config, "selection_status": selection_status}
    return candidate_metadata(families)


def candidate_metadata(families: dict) -> dict:
    return {
        "schema": LOCK_SCHEMA, "cheap": CHEAP, "strong": STRONG, "families": families,
        "generator_models": {key: value.model for key, value in MODELS.items()},
        "generator_prices": {key: list(map(str, generator_terms(key)[0])) for key in MODELS},
        "max_output_tokens": DEV_MAX_OUTPUT_TOKENS, "classifier_prod": llm_config(NANO, .70),
        "reference_scorer": REFERENCE_SCORER_V2, "judge": "none", "selection_rule": SELECTION_RULE,
    }


def safe_candidate_metadata(lock: dict) -> bool:
    """Whitelist the publishable lock without consulting local dev or held-out artifacts."""
    if not isinstance(lock, dict) or not isinstance(families := lock.get("families"), dict):
        return False
    if families.keys() != set(FAMILIES) or lock != candidate_metadata(families):
        return False
    for family, item in families.items():
        if (not isinstance(item, dict) or item.keys() != {"sha256", "config", "selection_status"}
                or not isinstance(digest := item["sha256"], str)
                or len(digest) != 64 or any(digit not in "0123456789abcdef" for digit in digest)
                or not isinstance(item["selection_status"], str) or item["selection_status"] not in SELECTION_STATUSES
                or not isinstance(config := item["config"], dict)):
            return False
        if family == "llm_luna":
            options = config.get("routes")
            threshold = config.get("confidence_threshold")
            if (not isinstance(options, dict) or not isinstance(medium := options.get("medium"), str)
                    or medium not in MODELS or threshold not in LLM_THRESHOLDS
                    or config != llm_config(LUNA, threshold, medium)):
                return False
        else:
            k = config.get("k")
            kind = "logistic" if family == "rules_best" else "knn"
            if (config.keys() != {"kind", "threshold", "k"} or config["kind"] != kind
                    or config["threshold"] not in TAUS
                    or (k is not None if kind == "logistic" else type(k) is not int or k not in KS)):
                return False
    return True


def fit(cases: list[dict], matrix: Path, embedding_path: Path, h2: Path, out: Path,
        historical: Path | None = None) -> dict:
    cheap, cheap_info, cheap_old_cost = load_outcomes(cases, matrix, CHEAP)
    strong, strong_info, strong_old_cost = load_outcomes(cases, matrix, STRONG)
    embeddings = json.loads(embedding_path.read_bytes())
    timing_rows = read_rows(matrix / EMBEDDING_SAMPLES)
    measured = defaultdict(list)
    for row in timing_rows.values():
        if row["status"] == "success":
            measured[row["grading"]].append(row["latency_ms"])
    labels = {key: read_rows(h2 / f"labels_{key}.jsonl") for key in (LUNA, NANO)}
    classifier_overhead = {}
    for model, rows in labels.items():
        present = [rows[case["case_id"]] for case in cases if case["case_id"] in rows]
        classifier_overhead[model] = {
            "pending_calls": sum(not row["usage_reported"] for row in present),
            "pending_usd": str(sum(
                (Decimal(row["cost_usd"]) for row in present if not row["usage_reported"] and row["cost_usd"]), ZERO,
            )),
            "error_retry_usd": str(sum(
                (Decimal(row["cost_usd"]) for row in present if row["usage_reported"]
                 and row["status"] != "ok" and row["cost_usd"]), ZERO,
            )),
        }
    samples, method_by_id = [], {}
    for row in cases:
        cid, prompt = row["case_id"], row["prompt"]
        if cid not in cheap or cid not in strong:
            continue
        record = embeddings[cid]
        if record["prompt_sha256"] != prompt_hash(prompt):
            raise ValueError("Cached embedding does not match dev prompt")
        template = f"{row['domain']}:{row['pilot_template']}" if row.get("pilot_template") else None
        method_by_id[cid] = row["grading"]
        samples.append(Sample(cid, row["lineage"], prompt, cheap[cid], strong[cid], template,
                              tuple(record["vector"]), record["tokens"]))
    folds = grouped_folds(samples)
    samples = [sample for fold in folds for sample in fold]
    n = len(samples)
    if not n:
        raise ValueError("Pair 2 replay needs paired dev cases")
    zero, local = [ZERO] * n, [0.] * n
    candidates = defaultdict(list)
    embedding_costs = [sample.embedding_tokens * EMBED_PRICE / 1_000_000 for sample in samples]
    embedding_latency = [0. if measured[method_by_id[sample.case_id]] else embeddings[sample.case_id].get("latency_ms")
                         for sample in samples]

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
                [ZERO if row["status"] != "ok" else
                 Decimal(row["cost_usd"]) if row["usage_reported"] and row["cost_usd"] is not None else None
                 for row in rows],
                [row["latency_ms"] for row in rows])

    for threshold, medium in product(LLM_THRESHOLDS, MODELS):
        candidates["llm_luna"].append(classifier(LUNA, llm_config(LUNA, threshold, medium)))
    fixed_cheap = _point(samples, [False] * n, zero)
    fixed_strong = _point(samples, [True] * n, zero)
    points = {
        family: [(config, _point(samples, routes, fees)) for config, routes, fees, _ in candidates[family]]
        for family in FAMILIES
    }
    choices = {family: select([point for _, point in points[family]], fixed_strong, n) for family in FAMILIES}
    selected = {family: candidates[family][choices[family][0]] for family in choices}
    routing = {
        "fixed_cheap": (None, [False] * n, zero, local), "fixed_strong": (None, [True] * n, zero, local),
        "rules_only": (None, [(classify_prompt(_regression_safe_text(sample.text)).difficulty or "hard") == "hard"
                              for sample in samples], zero, local),
        "classifier_prod": classifier(NANO, llm_config(NANO, .70)), **selected,
    }
    observations, generation_latency, by_grading = {}, {}, {}
    for name, (config, routes, costs, latencies) in routing.items():
        observations[name] = {}
        generator_times = []
        for i, (sample, use, fee, latency) in enumerate(zip(samples, routes, costs, latencies, strict=True)):
            row = sample.strong if use else sample.cheap
            if row.latency_ms is not None:
                generator_times.append(row.latency_ms)
            old_fee = fee
            if config and config["kind"] == "llm":
                label = labels[config["classifier"]][sample.case_id]
                old_fee = Decimal(label["cost_usd"]) if label["cost_usd"] is not None else None
            old_generation = (strong_old_cost if use else cheap_old_cost)[sample.case_id]
            timing = tuple(measured[method_by_id[sample.case_id]]) if name == "embedding_best" else ()
            observations[name][i] = Measurement(
                row.status == "correct", row.generator_cost + fee if row.generator_cost is not None and fee is not None
                else None, fee, row.latency_ms + latency if row.latency_ms is not None and latency is not None
                else None, latency, use,
                old_cost=old_generation + old_fee if old_generation is not None and old_fee is not None else None,
                latency_samples_ms=timing,
            )
        by_grading[name] = {}
        for method in AUTO:
            results = [observations[name][i] for i, sample in enumerate(samples)
                       if method_by_id[sample.case_id] == method]
            by_grading[name][method] = {"correct": sum(row.correct for row in results), "cases": len(results)}
        generation_latency[name] = {
            "p50_ms": percentile(generator_times, .5), "p95_ms": percentile(generator_times, .95),
            "coverage": len(generator_times),
        }
    out.mkdir(parents=True, exist_ok=False)
    saved = {}
    for family, (config, *_) in selected.items():
        path = out / f"{family}.json"
        write_json(path, _artifact(family, config, samples))
        saved[family] = {"sha256": sha(path), "config": config, "selection_status": choices[family][1]}
    baselines = {"fixed_cheap": fixed_cheap, "fixed_strong": fixed_strong}
    for name in ("rules_only", "classifier_prod"):
        _, routes, fees, _ = routing[name]
        baselines[name] = _point(samples, routes, fees)
    for share_pct in range(10, 100, 10):
        share = Fraction(share_pct, 100)
        baselines[f"random_{share_pct}"] = CurvePoint(
            fixed_cheap.correct * (1 - share) + fixed_strong.correct * share,
            fixed_cheap.cost * (1 - share) + fixed_strong.cost * share
            if fixed_cheap.cost is not None and fixed_strong.cost is not None else None,
            share,
        )
    oracle = [oracle_choice(observations["fixed_cheap"][i], observations["fixed_strong"][i]) for i in range(n)]
    baselines["oracle"] = CurvePoint(
        Fraction(sum(row.correct for row in oracle)),
        Fraction(sum((row.cost for row in oracle), ZERO)) if all(row.cost is not None for row in oracle) else None,
        Fraction(sum(row.strong for row in oracle), n),
    )
    usage_path = matrix / GEMINI_USAGE
    observed_usage = [usage for line in usage_path.read_bytes().splitlines()
                      for usage in json.loads(line)["usage"]] if usage_path.is_file() else []
    embedding_times = [time for by_method in measured.values() for time in by_method]
    report = {
        "input_cases": len(cases), "cohort": n, "fold_sizes": list(map(len, folds)), "judge": "none",
        "reference_scorer": REFERENCE_SCORER_V2, "matrix": {CHEAP: cheap_info, STRONG: strong_info},
        "selected": saved, "selection_rule": SELECTION_RULE,
        "curve": _curve_rows(points, choices, baselines, fixed_strong, n),
        "generation_latency": generation_latency, "strategies": paired_metrics(observations, len(cases)),
        "by_grading": by_grading, "classifier_overhead": classifier_overhead,
        "gemini_usage": {
            "responses_with_usage": len(observed_usage),
            "responses_with_thinking": sum(row["thinking_tokens"] > 0 for row in observed_usage),
            "thinking_tokens": sum(row["thinking_tokens"] for row in observed_usage),
            "completion_tokens": sum(row["completion_tokens"] for row in observed_usage),
        },
        "embedding_sample": {"sent": len(timing_rows), "measured": len(embedding_times),
                             "p50_ms": percentile(embedding_times, .5), "p95_ms": percentile(embedding_times, .95)},
        "historical_flash_lite": historical_comparison(cases, matrix, historical) if historical else None,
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
    replay.add_argument("--historical-flash-lite", type=Path)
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
        fit(automatic_dev(args.dataset), args.matrix, args.embeddings, args.h2, args.output, args.historical_flash_lite)
        return 0
    current = candidate_lock(args.families)
    write_json(args.candidate_lock, current)
    print(sha(args.candidate_lock))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
