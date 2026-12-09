"""Offline cost/quality replay and development fit for the G3 benchmark."""

import argparse
import csv
import hashlib
import json
import math
import re
import subprocess
import unicodedata
from collections import Counter, defaultdict, deque
from dataclasses import replace
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path

from eval.outcomes import SCORED, Outcome, build_report, label_state, read_rows, summarize
from eval.pilot_data import score_answer
from eval.run_clean_benchmark import build_generator_arms
from eval.run_heldout_e2e import CHEAP, FIXED_CHEAP, STRONG, answer_arms, heldout_cases, pool
from eval.run_route_quality import label_cost
from src.services.prompt_routing import classify_prompt

OUTPUT = Path("eval/results/f05-g3-benchmark")
HELDOUT = Path("eval/results/f05-heldout-e2e")
DEV = Path("eval/results/f05-clean-2domain-dev")
DEV_CASES = Path("eval/datasets/clean_v1/dev.jsonl")
NEW_HELDOUT = Path("eval/datasets/g3_heldout_v1/cases.jsonl")
SMOKE = Path("eval/handoff/evidence/public-benchmark-smoke.json")
SEED = 20261204
TOKEN = re.compile(r"(?u)\b\w\w+\b")
QUALITY = Decimal("0.95")
SAVING = Decimal("0.40")
B3_STRATEGIES = ("fixed_cheap", "fixed_strong", "rules_only", "router_current", "router_v2")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prompt_hash(prompt: str) -> str:
    return sha(" ".join(unicodedata.normalize("NFKC", prompt).casefold().split()).encode())


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def code_provenance():
    return {
        "code_base_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "runner_sha256": file_sha(Path(__file__)),
    }


def rules_arm(prompt: str, cheap: str, strong: str) -> str:
    return cheap if classify_prompt(prompt).difficulty in ("easy", "medium") else strong


def replay_labels(labels, arms, ids, threshold):
    outcomes = {}
    by_reason = defaultdict(list)
    for case in ids:
        row = labels.get(case)
        state = label_state(row)
        if state in ("not_run", "egress_denied"):
            outcomes[case] = Outcome(state, uses_classifier=True)
            continue
        reason = None
        if state == "failed" or row.get("difficulty") not in ("easy", "medium", "hard"):
            reason = "classifier_error"
        elif row.get("confidence") is None or row["confidence"] < threshold:
            reason = "low_confidence"
        model = STRONG if reason or row["difficulty"] == "hard" else CHEAP
        answer = arms[model][case]
        classifier_latency = row.get("latency_ms")
        latency = None
        if answer.latency_ms is not None and classifier_latency is not None:
            latency = answer.latency_ms + classifier_latency
        if reason:
            by_reason[reason].append(case)
        outcomes[case] = replace(answer, uses_classifier=True, classifier_cost=label_cost(row),
                                 latency_ms=latency,
                                 classifier_fallback=reason is not None)
    return outcomes, dict(by_reason)


def oracle(arms, ids, strong):
    choices = {}
    for case in ids:
        correct = [arm[case] for arm in arms.values() if arm[case].status == "correct"]
        if not correct:
            choices[case] = arms[strong][case]
            continue
        measured = [out for out in correct if out.generator_cost is not None]
        winner = min(measured, key=lambda out: out.generator_cost) if measured else correct[0]
        choices[case] = replace(winner, generator_cost=None) if len(correct) != len(measured) else winner
    return choices


def chart(output, points, references, n):
    from matplotlib import pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 5.2))
    ax.plot([p[0] for p in points], [p[1] for p in points], color="#166c59", marker="o", label="Router confidence")
    labels = []
    for cost, accuracy, name in points:
        if labels and accuracy == labels[-1][0][1] and cost - labels[-1][0][0] < 0.0008:
            labels[-1].append((cost, accuracy, name))
        else:
            labels.append([(cost, accuracy, name)])
    for group in labels:
        first, last = group[0], group[-1]
        name = first[2] if len(group) == 1 else f"{first[2]}–{last[2]}"
        ax.annotate(name, ((first[0] + last[0]) / 2, first[1]), xytext=(0, 8), textcoords="offset points",
                    ha="center", fontsize=8, color="#195a4e")
    for (cost, accuracy, name), marker in zip(references, ["s", "v", "D", "^", "*"], strict=True):
        ax.scatter(cost, accuracy, marker=marker, s=105, label=name, zorder=3)
    ax.set(xlabel=f"Tổng chi phí trên {n} ca chung (USD)", ylabel="Tỷ lệ đúng (%)",
           title="Replay G3 — chi phí và chất lượng trên ma trận lịch sử")
    ax.grid(alpha=0.22)
    ax.legend(loc="best", frameon=False)
    ax.margins(0.12)
    fig.tight_layout()
    fig.savefig(output / "b1-cost-quality.png", dpi=180)
    plt.close(fig)


def run_b1(output):
    cases = heldout_cases()
    ids = [row["case_id"] for row in cases]
    source = json.loads((HELDOUT / "manifest.json").read_text(encoding="utf-8"))
    if sha("\n".join(ids).encode()) != source["case_ids_sha256"]:
        raise ValueError("The reconstructed 64 cases do not match the saved benchmark manifest")
    arms = answer_arms(HELDOUT, ids)
    labels = read_rows(HELDOUT / "labels_nano54.jsonl")
    routing_models = [CHEAP, STRONG]
    refs = {
        f"Fixed-cheap ({FIXED_CHEAP})": ([FIXED_CHEAP], arms[FIXED_CHEAP]),
        f"Fixed-cheap ({CHEAP})": ([CHEAP], arms[CHEAP]),
        f"Fixed-strong ({STRONG})": ([STRONG], arms[STRONG]),
        "Rules-only": (routing_models, {
            row["case_id"]: arms[rules_arm(row["prompt"], CHEAP, STRONG)][row["case_id"]] for row in cases
        }),
        "Oracle": (list(arms), oracle(arms, ids, STRONG)),
    }
    swept = {f"{i / 100:.2f}": replay_labels(labels, arms, ids, i / 100) for i in range(50, 96, 5)}
    common = []
    for case in ids:
        outcomes = [arm[case] for _, arm in refs.values()] + [outcomes[case] for outcomes, _ in swept.values()]
        if all(out.generator_cost is not None and (not out.uses_classifier or out.classifier_cost is not None)
               for out in outcomes):
            common.append(case)
    if not common:
        raise ValueError("No common billed cases can be plotted")
    rows = []
    for name, models, outcomes, reasons in (
        [(name, models, outcomes, {}) for name, (models, outcomes) in refs.items()]
        + [(name, routing_models, outcomes, reasons) for name, (outcomes, reasons) in swept.items()]
    ):
        all_metrics = summarize(outcomes, ids)
        plot_metrics = summarize(outcomes, common)
        fallback = sorted({case for members in reasons.values() for case in members})
        other = [case for case in ids if case not in fallback]
        rows.append({
            "strategy": name, "generator_models": models, "classifier_model": "nano54" if name in swept else None,
            "all": all_metrics, "plot": plot_metrics,
            "fallback_reasons": {reason: len(members) for reason, members in reasons.items()},
            "fallback": summarize(outcomes, fallback) if fallback else None,
            "without_fallback": summarize(outcomes, other) if fallback else None,
        })
    write_json(output / "b1-replay.json", {
        "source": source, "plot_case_ids": common, "strategies": rows, **code_provenance(),
    })
    with (output / "b1-cost-quality.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["strategy", "correct_all", "cases_all", "cost_cases_all", "cost_usd_all",
                         "correct_plot", "cases_plot", "cost_usd_plot", "classifier_fallbacks",
                         "generator_models", "classifier_model"])
        for row in rows:
            a, p = row["all"], row["plot"]
            writer.writerow([row["strategy"], a["correct"], a["cases"], a["total_cost_cases"], a["total_cost_usd"],
                             p["correct"], p["cases"], p["total_cost_usd"], a["classifier_fallback_cases"],
                             " / ".join(row["generator_models"]), row["classifier_model"]])
    points = [(float(row["plot"]["total_cost_usd"]), 100 * row["plot"]["correct"] / len(common), row["strategy"])
              for row in rows]
    chart(output, points[len(refs):], points[:len(refs)], len(common))


def stratified_cases(rows, count, excluded_ids, excluded_hashes):
    families = defaultdict(deque)
    seen_ids = set(excluded_ids)
    seen_hashes = set(excluded_hashes)
    for row in sorted(rows, key=lambda row: sha(f"{SEED}:{row['case_id']}".encode())):
        case, prompt = row["case_id"], row["prompt"]
        fingerprint = prompt_hash(prompt)
        if case in seen_ids or fingerprint in seen_hashes or sha(prompt.encode()) in excluded_hashes:
            continue
        seen_ids.add(case)
        seen_hashes.add(fingerprint)
        families[row["family"]].append(row)
    chosen = []
    while families and len(chosen) < count:
        for family in sorted(families):
            chosen.append(families[family].popleft())
            if len(chosen) == count:
                break
        families = {family: rows for family, rows in families.items() if rows}
    if len(chosen) < count:
        raise ValueError(f"Only {len(chosen)} eligible RouterBench cases, need {count}")
    return chosen


def choose_threshold(metrics, strong):
    def measured(row):
        return row["total_cost_cases"] == strong["cases"] and row["total_cost_usd"] is not None

    def cost(row):
        return Decimal(row["total_cost_usd"]) if measured(row) else Decimal("Infinity")

    quality_floor = math.ceil(QUALITY * strong["correct"])
    qualified = []
    if strong["correct"] and measured(strong):
        qualified = [row for row in metrics if row["correct"] >= quality_floor
                     and cost(row) <= cost(strong) * (1 - SAVING)]
    if qualified:
        return min(qualified, key=lambda row: (cost(row), -row["correct"], row["threshold"])), True
    return min(metrics, key=lambda row: (-row["correct"], cost(row), row["threshold"])), False


def features(prompt):
    tokens = TOKEN.findall(prompt.lower())
    return set(tokens) | {f"{left} {right}" for left, right in zip(tokens, tokens[1:])}


def fit_router(train, labels):
    from sklearn.feature_extraction import DictVectorizer
    from sklearn.linear_model import LogisticRegression

    vectorizer = DictVectorizer()
    vectors = vectorizer.fit_transform([{token: 1 for token in features(row["prompt"])} for row in train])
    model = LogisticRegression(random_state=SEED, max_iter=400).fit(vectors, labels)
    return {
        "features": "binary word unigrams/bigrams, unicode regex, lowercased",
        "intercept": float(model.intercept_[0]),
        "weights": dict(zip(vectorizer.get_feature_names_out(), map(float, model.coef_[0]), strict=True)),
        "sklearn_version": version("scikit-learn"),
    }


def probability(model, prompt):
    value = model["intercept"] + math.fsum(model["weights"].get(word, 0) for word in sorted(features(prompt)))
    return 1 / (1 + math.exp(-value))


def routed(rows, arms, cheap, strong, scores, threshold):
    return {row["case_id"]: arms[cheap if scores[row["case_id"]] >= threshold else strong][row["case_id"]] for row in rows}


def calibrate(validation, arms, model, cheap, strong):
    ids = [row["case_id"] for row in validation]
    scores = {row["case_id"]: probability(model, row["prompt"]) for row in validation}
    baseline = summarize(arms[strong], ids)
    grid = [{"threshold": i / 100, **summarize(routed(validation, arms, cheap, strong, scores, i / 100), ids)}
            for i in range(0, 101, 5)]
    selected, passed = choose_threshold(grid, baseline)
    return {"threshold": selected["threshold"], "met_dev_targets": passed, "selected": selected, "strong": baseline}


def run_b2(output, matrix):
    smoke = json.loads(SMOKE.read_text(encoding="utf-8"))["routerbench_manifest_without_prompt"]
    with matrix.open(encoding="utf-8") as source:
        rows = [json.loads(line) for line in source if line.strip()]
    cases = stratified_cases(rows, 1500, {r["case_id"] for r in smoke["cases"]},
                             {r["prompt_hash"] for r in smoke["cases"]})
    test, validation, train = cases[:300], cases[300:600], cases[600:]
    cheap, strong = smoke["historical_generators"]["cheap"], smoke["historical_generators"]["strong"]
    arms = {
        model: {row["case_id"]: Outcome("correct" if row[f"{tier}_score"] == 1 else "wrong",
                                        model, Decimal(str(row[f"{tier}_cost"]))) for row in cases}
        for tier, model in (("cheap", cheap), ("strong", strong))
    }
    packed = {"source_revision": smoke["revision"], "source_sha256": smoke["source_sha256"],
              "matrix_jsonl_sha256": file_sha(matrix), "seed": SEED, "models": [cheap, strong],
              "eligible_binary_rows": len(rows), **code_provenance(),
              "splits": {name: [{"id": row["case_id"], "family": row["family"], "prompt_sha256": prompt_hash(row["prompt"])}
                               for row in split] for name, split in (("test", test), ("validation", validation), ("train", train))}}
    write_json(output / "b2-manifest.json", packed)
    model = fit_router(train, [int(row["cheap_score"]) for row in train])
    decision = calibrate(validation, arms, model, cheap, strong)
    write_json(output / "b2-router-lock.json", {
        "algorithm_sha256": sha(json.dumps(model, sort_keys=True).encode()),
        "sklearn_version": model["sklearn_version"], "decision": decision,
    })
    ids = [row["case_id"] for row in test]
    scores = {row["case_id"]: probability(model, row["prompt"]) for row in test}
    strategies = {
        "fixed_cheap": arms[cheap], "fixed_strong": arms[strong],
        "rules_only": {row["case_id"]: arms[rules_arm(row["prompt"], cheap, strong)][row["case_id"]] for row in test},
        "oracle": oracle(arms, ids, strong),
        "router_v2": routed(test, arms, cheap, strong, scores, decision["threshold"]),
    }
    groups = defaultdict(list)
    for row in test:
        groups[row["family"]].append(row["case_id"])
    report = build_report(strategies, ids, bases=("fixed_strong", "rules_only"), groups=groups,
                          cheap=arms[cheap], strong=arms[strong])
    report.update({"models": [cheap, strong], "fit": decision, "test_families": dict(Counter(r["family"] for r in test)),
                   "historical_replay": True, "router_additional_api_cost_usd": "0"})
    write_json(output / "b2-replay.json", report)


def run_b3_fit(output):
    from sklearn.model_selection import GroupShuffleSplit

    cheap, strong = "gemini_flash_lite", "gpt54_mini"
    cases = list(read_rows(DEV_CASES).values())
    arms = build_generator_arms(cases, DEV)
    eligible = [row for row in cases if all(arms[key][row["case_id"]].status in SCORED for key in (cheap, strong))]
    train_idx, validation_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=SEED).split(
        eligible, groups=[row["lineage"] for row in eligible]))
    train = [eligible[i] for i in train_idx]
    validation = [eligible[i] for i in validation_idx]
    model = fit_router(train, [int(arms[cheap][row["case_id"]].status == "correct") for row in train])
    decision = calibrate(validation, arms, model, cheap, strong)
    write_json(output / "b3-router-lock.json", {
        "algorithm": model, "decision": decision, "seed": SEED, "dev_dataset_sha256": file_sha(DEV_CASES),
        "models": {"cheap": "gemini-3.5-flash-lite", "strong": "gpt-5.4-mini"},
        "excluded_unscored": len(cases) - len(eligible),
        "train_ids": [row["case_id"] for row in train], "validation_ids": [row["case_id"] for row in validation],
        "training_provenance": {name: file_sha(DEV / name) for name in
                                ("answers_gemini_flash_lite.jsonl", "answers_gpt54_mini.jsonl", "judge_reviews.jsonl")},
        **code_provenance(),
    })


def b3_pick(lock, prompt):
    score = probability(lock["algorithm"], prompt)
    tier = "cheap" if score >= lock["decision"]["threshold"] else "strong"
    return {"model": lock["models"][tier], "tier": tier, "cheap_correct_probability": score}


def freeze_b3_holdout(output):
    with NEW_HELDOUT.open(encoding="utf-8") as file:
        cases = [json.loads(line) for line in file if line.strip()]
    domains = Counter(case["domain"] for case in cases)
    if domains != {"it-helpdesk": 30, "cskh": 30}:
        raise ValueError("G3 requires 30 new held-out cases per domain")
    older = list(pool().values()) + list(read_rows(DEV_CASES).values())
    older += list(read_rows(DEV_CASES.with_name("heldout.jsonl")).values())
    ids = {case["case_id"] for case in cases}
    fingerprints = {prompt_hash(case["prompt"]) for case in cases}
    lineages = {case["lineage"] for case in cases}
    if (len(ids) != len(cases) or len(fingerprints) != len(cases)
            or any(case["case_id"] in ids or prompt_hash(case["prompt"]) in fingerprints
                   or case.get("lineage") in lineages for case in older)):
        raise ValueError("G3 held-out cases overlap a known case or prompt")
    if any(case["split"] != "heldout" or case["grading"] != "json"
           or set(case["answer"]) != {"result"} for case in cases):
        raise ValueError("Every G3 held-out case needs a deterministic JSON reference")

    lock_path = output / "b3-router-lock.json"
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    picks = {case["case_id"]: b3_pick(lock, case["prompt"]) for case in cases}
    write_json(output / "b3-heldout-manifest.json", {
        "scope": "new synthetic text cases; scoring and live execution pending",
        "dataset": NEW_HELDOUT.as_posix(), "dataset_sha256": file_sha(NEW_HELDOUT),
        "scorer": "eval.pilot_data.score_answer", "scorer_sha256": file_sha(Path("eval/pilot_data.py")),
        "cases": sorted(ids), "domains": dict(domains), "legacy_cases_checked": len(older),
        "router_lock_sha256": file_sha(lock_path),
        "offline_picks_by_tier": dict(Counter(result["tier"] for result in picks.values())),
        "offline_picks": picks,
    })


def b3_acceptance(router, strong):
    complete = all(row["completed_cases"] == row["cases"] for row in (router, strong))
    priced = all(row["total_cost_cases"] == row["cases"] and row["total_cost_usd"] is not None
                 for row in (router, strong))
    retention = Decimal(router["correct"]) / strong["correct"] if complete and strong["correct"] else None
    strong_cost = Decimal(strong["total_cost_usd"]) if priced else None
    saving = 1 - Decimal(router["total_cost_usd"]) / strong_cost if strong_cost else None
    quality_pass = retention >= QUALITY if retention is not None else None
    cost_pass = saving >= SAVING if saving is not None else None
    return {
        "complete": complete, "billed_complete": priced,
        "quality_retention": float(retention) if retention is not None else None,
        "minimum_correct": math.ceil(QUALITY * strong["correct"]) if complete and strong["correct"] else None,
        "saving": float(saving) if saving is not None else None,
        "quality_pass": quality_pass, "cost_pass": cost_pass,
        "passed": quality_pass is True and cost_pass is True and complete,
    }


def b3_report(output, observations):
    """Score exported execution rows. Cost is the full per-case sum from the evaluator ledger."""
    manifest = json.loads((output / "b3-heldout-manifest.json").read_text(encoding="utf-8"))
    if manifest["dataset_sha256"] != file_sha(NEW_HELDOUT):
        raise ValueError("Held-out changed after the manifest was frozen")
    if manifest["router_lock_sha256"] != file_sha(output / "b3-router-lock.json"):
        raise ValueError("Router changed after the held-out manifest was frozen")
    cases = read_rows(NEW_HELDOUT)
    ids = manifest["cases"]
    if len(ids) != 60 or set(cases) != set(ids):
        raise ValueError("Held-out manifest does not describe the frozen 60 cases")
    strategies = {arm: {case: Outcome("not_run") for case in ids} for arm in B3_STRATEGIES}
    fallback_groups = {arm: defaultdict(set) for arm in B3_STRATEGIES}
    seen = set()
    with observations.open(encoding="utf-8") as file:
        for line in file:
            if not line.strip():
                continue
            row = json.loads(line)
            arm, case = row["strategy"], row["case_id"]
            if arm not in strategies or case not in cases or (arm, case) in seen:
                raise ValueError("Unexpected or duplicate observation")
            seen.add((arm, case))
            state = row["outcome"]
            if state not in ("success", "error", "timeout", "egress_denied", "not_run"):
                raise ValueError("Unexpected observation outcome")
            cost = Decimal(str(row["cost_usd"])) if row.get("cost_usd") is not None else None
            if cost is not None and (not cost.is_finite() or cost < 0):
                raise ValueError("Observation cost must be finite and nonnegative")
            if state == "success":
                if "response" in row:
                    correct = score_answer(row["response"], cases[case]["answer"])
                else:
                    correct = row.get("answer_pass")
                    if type(correct) is not bool or not re.fullmatch(r"[0-9a-f]{64}", row.get("response_sha256") or ""):
                        raise ValueError("Successful observations need a response or a scored response hash")
                status = "correct" if correct else "wrong"
            else:
                status = "provider_error" if state in ("error", "timeout") else state
            strategies[arm][case] = Outcome(status, row.get("first_model"), cost, latency_ms=row.get("latency_ms"))
            for reason in row.get("fallback_reasons", []):
                fallback_groups[arm][reason].add(case)

    domains = {domain: [case for case in ids if cases[case]["domain"] == domain] for domain in manifest["domains"]}
    report = build_report(strategies, ids, bases=("fixed_strong", "rules_only", "router_current"),
                          groups=domains, cheap=strategies["fixed_cheap"], strong=strategies["fixed_strong"])
    for arm, reasons in fallback_groups.items():
        fallbacks = set.union(*reasons.values()) if reasons else set()
        ran = [case for case in ids if strategies[arm][case].status not in ("not_run", "egress_denied")]
        metrics = report["strategies"][arm]
        metrics["fallback_reasons"] = {reason: len(members) for reason, members in reasons.items()}
        metrics["fallback_rate"] = len(fallbacks) / len(ran) if ran else None
        if metrics["fallback_rate"] is not None and metrics["fallback_rate"] > 0.20:
            metrics["fallback"] = summarize(strategies[arm], sorted(fallbacks))
            metrics["without_fallback"] = summarize(strategies[arm], [case for case in ran if case not in fallbacks])
    acceptance = b3_acceptance(report["strategies"]["router_v2"], report["strategies"]["fixed_strong"])
    acceptance["comparison_complete"] = all(stats["completed_cases"] == len(ids) for stats in report["strategies"].values())
    acceptance["passed"] &= acceptance["comparison_complete"]
    report["acceptance"] = acceptance
    report["observations_sha256"] = file_sha(observations)
    report["heldout_sha256"] = manifest["dataset_sha256"]
    report["router_lock_sha256"] = manifest["router_lock_sha256"]
    write_json(output / "b3-evaluation.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("b1", "b2", "b3-fit", "b3-freeze", "b3-pick", "b3-report"))
    parser.add_argument("--matrix", type=Path)
    parser.add_argument("--observations", type=Path)
    parser.add_argument("--prompt")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.stage == "b1":
        run_b1(args.output)
    elif args.stage == "b2":
        if args.matrix is None:
            parser.error("b2 requires the verified RouterBench JSONL export via --matrix")
        run_b2(args.output, args.matrix)
    elif args.stage == "b3-fit":
        run_b3_fit(args.output)
    elif args.stage == "b3-freeze":
        freeze_b3_holdout(args.output)
    elif args.stage == "b3-report":
        if args.observations is None:
            parser.error("b3-report requires --observations with exported executions")
        b3_report(args.output, args.observations)
    else:
        if not args.prompt:
            parser.error("b3-pick requires --prompt")
        lock = json.loads((args.output / "b3-router-lock.json").read_text(encoding="utf-8"))
        print(json.dumps(b3_pick(lock, args.prompt)))


if __name__ == "__main__":
    main()
