"""Báo cáo nháp giá trị router từ hai ma trận F05 đã lưu, chỉ chạy offline."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from decimal import Decimal
from html import escape
from pathlib import Path

from eval import run_clean_benchmark as clean
from eval import run_heldout_e2e as heldout
from eval.outcomes import SCORED, Outcome, bootstrap_diff, compare, percentile, read_rows, strong_only_cases, summarize
from eval.run_route_quality import classifier_strategy
from src.services.prompt_routing import classify_prompt

DEFAULT_OUTPUT = Path("eval/results/f05-router-value-draft")
REPORT_SCHEMA = "f05-router-value-draft-v1"
SEED = 20261125
ROUNDS = 10_000
PGR_MIN_GAP = 5
PGR_SMALL_GAP = "chênh lệch quá nhỏ"
DOMAINS = ("it-helpdesk", "cskh")
CLEAN_CLASSIFIERS = ("gpt54_nano_v1", "gpt5_nano_v1", "gpt4o_mini_v1")
SWEEP = tuple(i / 100 for i in range(50, 96, 5))

Outcomes = dict[str, Outcome]
Scores = dict[str, float]


@dataclass(frozen=True)
class DraftThresholds:
    strong_margin: float = .05
    min_cost_savings: float = .30
    min_cheap_delta: float = 0
    min_random_delta: float = 0


@dataclass(frozen=True)
class RandomArm:
    probabilities: Scores
    summary: dict


@dataclass(frozen=True)
class Matrix:
    key: str
    title: str
    source: Path
    cases: list[dict]
    arms: dict[str, Outcomes]
    pairs: tuple[tuple[str, str], ...]
    routers: dict[tuple[str, str], dict[str, Outcomes]]


def wilson(correct: int, n: int) -> list[float] | None:
    if not n:
        return None
    z = 1.959963984540054
    p = correct / n
    correction = 1 + z * z / n
    center = (p + z * z / (2 * n)) / correction
    radius = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / correction
    return [max(0., center - radius), min(1., center + radius)]


def scores(arm: Outcomes, ids: list[str]) -> Scores:
    return {i: float(arm[i].status == "correct") for i in ids if arm[i].status in SCORED}


def paired(left: Outcomes | Scores, right: Outcomes | Scores, ids: list[str]) -> dict:
    left_is_outcome = isinstance(next(iter(left.values()), None), Outcome)
    right_is_outcome = isinstance(next(iter(right.values()), None), Outcome)
    if left_is_outcome and right_is_outcome:
        return compare(left, right, ids)
    a = scores(left, ids) if left_is_outcome else left
    b = scores(right, ids) if right_is_outcome else right
    common = [i for i in ids if i in a and i in b]
    lhs = [a[i] for i in common]
    rhs = [b[i] for i in common]
    return {
        "cases": len(ids),
        "scored_pairs": len(common),
        "diff_left_minus_right": sum(x - y for x, y in zip(lhs, rhs, strict=True)) / len(common) if common else None,
        "bootstrap95": list(bootstrap_diff(lhs, rhs, rounds=ROUNDS, seed=SEED)),
    }


def performance_gain(arm: Outcomes, cheap: Outcomes, strong: Outcomes, ids: list[str]) -> tuple[float | None, int]:
    return gain_on_common_scores(scores(arm, ids), scores(cheap, ids), scores(strong, ids), ids)


def gain_on_common_scores(a: Scores, cheap: Scores, strong: Scores, ids: list[str]) -> tuple[float | None, int]:
    common = [i for i in ids if i in a and i in cheap and i in strong]
    gap = sum(strong[i] - cheap[i] for i in common)
    return (sum(a[i] - cheap[i] for i in common) / gap if gap >= PGR_MIN_GAP else None), len(common)


def assess(
    strong_delta: float | None, saving: float | None, cheap_lower: float | None, random_lower: float | None,
    limits: DraftThresholds,
) -> dict[str, bool | None]:
    core = None if strong_delta is None or saving is None else (
        strong_delta >= -limits.strong_margin and saving >= limits.min_cost_savings
    )
    return {
        "G-Core": core,
        "B": None if cheap_lower is None else cheap_lower > limits.min_cheap_delta,
        "C": None if random_lower is None else random_lower > limits.min_random_delta,
    }


def pareto_front(points: Mapping[str, tuple[Decimal, float] | None]) -> dict[str, bool | None]:
    complete = [point for point in points.values() if point is not None]
    return {
        name: None if point is None else not any(
            cost <= point[0] and quality >= point[1] and (cost < point[0] or quality > point[1])
            for cost, quality in complete
        )
        for name, point in points.items()
    }


def random_arm(cheap: Outcomes, strong: Outcomes, ids: list[str], strong_calls: int, calls: int) -> RandomArm:
    p = Decimal(strong_calls) / calls
    # Một model có xác suất dương phải có dữ liệu; tại p=0/1 chỉ cần model thực sự dùng.
    arms = [(probability, arm) for probability, arm in ((1 - p, cheap), (p, strong)) if probability]
    qualities = {
        i: tuple(arm[i].status == "correct" for _, arm in arms)
        for i in ids if all(arm[i].status in SCORED for _, arm in arms)
    }
    costs = {
        i: tuple(arm[i].generator_cost for _, arm in arms)
        for i in ids if all(arm[i].generator_cost is not None for _, arm in arms)
    }
    expected_by_case = {
        i: sum((weight * value for (weight, _), value in zip(arms, values, strict=True)), Decimal(0))
        for i, values in qualities.items()
    }
    probabilities = {i: float(value) for i, value in expected_by_case.items()}
    total_cost = sum((weight * value for values in costs.values()
                      for (weight, _), value in zip(arms, values, strict=True)), Decimal(0))
    n = len(qualities)
    correct = sum(expected_by_case.values(), Decimal(0))
    quality_ci, cost_ci = simulate_random(ids, qualities, costs, float(p))
    return RandomArm(probabilities, {
        "cases": len(ids), "correct": float(correct), "scored_cases": n,
        "accuracy": float(correct / n) if n else None,
        "wilson95": None, "simulation95_accuracy": quality_ci, "simulation95_total_cost_usd": cost_ci,
        "generator_cost_usd": str(total_cost) if costs else None,
        "total_cost_usd": str(total_cost) if costs else None, "total_cost_cases": len(costs),
        "cost_per_correct_usd": float(total_cost / correct) if correct and len(costs) == len(ids) else None,
        "p_strong": float(p), "strong_calls": float(p * len(ids)), "calls": len(ids),
        "matched_router_strong_calls": strong_calls, "matched_router_calls": calls,
    })


def simulate_random(ids, qualities, costs, p: float) -> tuple[list[float] | None, list[float] | None]:
    # Cùng một lần chọn ngẫu nhiên cho quality và phí trên mỗi ca; phí trong mô phỏng dùng float.
    rows = [(qualities.get(i), tuple(map(float, costs[i])) if i in costs else None)
            for i in ids if i in qualities or i in costs]
    rng = random.Random(SEED)
    accuracy_samples, cost_samples = [], []
    for _ in range(ROUNDS):
        correct, cost = 0, 0.
        for quality, prices in rows:
            selected = int(rng.random() < p) if 0 < p < 1 else 0
            if quality is not None:
                correct += quality[selected]
            if prices is not None:
                cost += prices[selected]
        if qualities:
            accuracy_samples.append(correct / len(qualities))
        if costs:
            cost_samples.append(cost)

    def interval(values: list[float]) -> list[float] | None:
        return [percentile(values, .025), percentile(values, .975)] if values else None

    return interval(accuracy_samples), interval(cost_samples)


def oracle(arms: list[Outcomes], ids: list[str]) -> Outcomes:
    """Chọn câu đúng rẻ nhất có thể xác định, rồi chọn câu sai rẻ nhất nếu mọi model đều sai."""
    result = {}
    for i in ids:
        rows = [arm[i] for arm in arms]
        candidates = [row for row in rows if row.status == "correct"]
        if not candidates and all(row.status == "wrong" for row in rows):
            candidates = rows
        result[i] = min(
            candidates, key=lambda row: (row.generator_cost is None, row.generator_cost or Decimal(0)),
        ) if candidates else Outcome("unscored")
    return result


def measured(arm: Outcomes, ids: list[str], strong: str, only: list[str]) -> dict:
    result = summarize(arm, ids)
    correct, n = result["correct"], result["scored_cases"]
    calls = sum(result["to_model"].values())
    strong_calls = result["to_model"].get(strong, 0)
    result.update(
        classifier_fallback_rate=result["classifier_fallback_cases"] / calls if calls else None,
        accuracy=correct / n if n else None,
        wilson95=wilson(correct, n),
        cost_per_correct_usd=float(Decimal(result["total_cost_usd"]) / correct)
        if correct and result["total_cost_cases"] == len(ids) else None,
        p_strong=strong_calls / calls if calls else None, strong_calls=strong_calls, calls=calls,
        strong_only_caught=sum(arm[i].status == "correct" for i in only),
        strong_only_scored=sum(arm[i].status in SCORED for i in only),
    )
    return result


def cost_saving(strategy: dict, strong: dict, cases: int) -> float | None:
    if strategy["total_cost_cases"] != cases or strong["total_cost_cases"] != cases or not cases:
        return None
    base = Decimal(strong["total_cost_usd"])
    return float(1 - Decimal(strategy["total_cost_usd"]) / base) if base else None


def analyze_group(
    ids: list[str], arms: dict[str, Outcomes], cheap_id: str, strong_id: str,
    routers: dict[str, Outcomes], limits: DraftThresholds,
) -> dict:
    cheap, strong = arms[cheap_id], arms[strong_id]
    oracle_pair = oracle([cheap, strong], ids)
    oracle_all = oracle(list(arms.values()), ids)
    only, determinable = strong_only_cases(cheap, strong, ids)
    strategies = {"always_cheap": cheap, "always_strong": strong, **routers,
                  "oracle_pair": oracle_pair, "oracle_all": oracle_all}
    summaries = {name: measured(arm, ids, strong_id, only) for name, arm in strategies.items()}
    random_refs: dict[str, RandomArm] = {}
    comparisons, claims = {}, {}
    for name, arm in strategies.items():
        summary = summaries[name]
        vs = {"cheap": paired(arm, cheap, ids), "strong": paired(arm, strong, ids)}
        comparisons[name] = vs
        summary["pgr"], summary["pgr_cases"] = performance_gain(arm, cheap, strong, ids)
        saving = cost_saving(summary, summaries["always_strong"], len(ids))
        summary["cost_saving_vs_strong"] = saving
        if name not in routers:
            continue
        reference_name = None
        if summary["calls"]:
            reference_name = f"random@{summary['p_strong']:.6f}"
            if reference_name not in random_refs:
                random_refs[reference_name] = random_arm(cheap, strong, ids, summary["strong_calls"], summary["calls"])
            vs["random"] = paired(arm, random_refs[reference_name].probabilities, ids)
        strong_pair = vs["strong"]
        strong_delta = None
        if ids and strong_pair["scored_pairs"] == len(ids):
            strong_delta = (strong_pair["left_only"] - strong_pair["right_only"]) / len(ids)
        cheap_lower = vs["cheap"]["bootstrap95"][0]
        random_lower = vs["random"]["bootstrap95"][0] if reference_name else None
        claims[name] = {"random_reference": reference_name, **assess(strong_delta, saving, cheap_lower, random_lower, limits)}

    for name, reference in random_refs.items():
        summary = reference.summary
        summaries[name] = summary
        probabilities = reference.probabilities
        comparisons[name] = {"cheap": paired(probabilities, cheap, ids), "strong": paired(probabilities, strong, ids)}
        summary["pgr"], summary["pgr_cases"] = gain_on_common_scores(
            probabilities, scores(cheap, ids), scores(strong, ids), ids,
        )
        summary["strong_only_caught"] = sum(probabilities[i] for i in only if i in probabilities)
        summary["strong_only_scored"] = sum(i in probabilities for i in only)
        summary["cost_saving_vs_strong"] = cost_saving(summary, summaries["always_strong"], len(ids))

    points = {
        name: (Decimal(s["total_cost_usd"]), s["accuracy"])
        if len(ids) and s["total_cost_cases"] == len(ids) == s["scored_cases"] else None
        for name, s in summaries.items()
    }
    for name, frontier in pareto_front(points).items():
        summary = summaries[name]
        summary["pareto"] = frontier
        summary["pgr_note"] = PGR_SMALL_GAP if summary["pgr"] is None and summary["pgr_cases"] else None
    return {
        "cases": len(ids), "strong_only": {"count": len(only), "coverage": determinable},
        "headroom_pair": comparisons["oracle_pair"]["cheap"],
        "headroom_all": comparisons["oracle_all"]["cheap"],
        "arms": summaries, "paired": comparisons, "claims": claims,
    }


def matrices() -> list[Matrix]:
    cases = heldout.heldout_cases()
    ids = [c["case_id"] for c in cases]
    arm_rows = heldout.answer_arms(heldout.OUT, ids)
    rules = {c["case_id"]: classify_prompt(c["prompt"]).difficulty in ("easy", "medium") for c in cases}
    heldout_pairs = ((heldout.CHEAP, heldout.STRONG), (heldout.FIXED_CHEAP, heldout.STRONG))
    labels = {name: read_rows(heldout.OUT / f"labels_{name}.jsonl") for name in heldout.CLASSIFIERS}
    heldout_routers = {
        (cheap, strong): {
            "rules_only": {i: arm_rows[cheap if rules[i] else strong][i] for i in ids},
            **{name: classifier_strategy(rows, arm_rows, ids, cheap, strong) for name, rows in labels.items()},
        }
        for cheap, strong in heldout_pairs
    }

    dev = clean.load_dataset(clean.DEFAULT_DATASET)
    dev_ids = [c["case_id"] for c in dev]
    dev_arms = clean.build_generator_arms(dev, clean.DEFAULT_OUT)
    tiers = clean.PRIMARY_BY_POLICY["2_tiers"]
    dev_pair = (tiers["easy"], tiers["hard"])
    dev_routers = {"rules_only": {
        c["case_id"]: dev_arms[tiers[classify_prompt(c["prompt"]).difficulty or "hard"]][c["case_id"]] for c in dev
    }}
    for name in CLEAN_CLASSIFIERS:
        rows = read_rows(clean.DEFAULT_OUT / f"labels_{name}.jsonl")
        for threshold in clean.THRESHOLDS[:2]:
            dev_routers[f"{name}@{threshold:.2f}"] = clean.evaluate_classifier_at_threshold(
                rows, dev_arms, dev_ids, threshold, "2_tiers",
            )
    return [
        Matrix("heldout64", "Held-out 25/11 · 64 ca", heldout.OUT, cases, arm_rows, heldout_pairs, heldout_routers),
        Matrix("clean_dev", "Clean v1 dev · 60 ca", clean.DEFAULT_OUT, dev, dev_arms, (dev_pair,), {dev_pair: dev_routers}),
    ]


def build_report(limits: DraftThresholds) -> dict:
    report = {
        "schema": REPORT_SCHEMA, "status": "ngưỡng chốt trước ngày 01/12/2026",
        "thresholds": asdict(limits), "simulation": {"seed": SEED, "rounds": ROUNDS},
        "matrices": {},
    }
    for matrix in matrices():
        stored_labels = {path.stem.removeprefix("labels_"): read_rows(path)
                         for path in sorted(matrix.source.glob("labels_*.jsonl"))}
        groups = {"all": [c["case_id"] for c in matrix.cases],
                  **{domain: [c["case_id"] for c in matrix.cases if c["domain"] == domain] for domain in DOMAINS}}
        report["matrices"][matrix.key] = {
            "title": matrix.title, "source": matrix.source.as_posix(), "cases": len(matrix.cases),
            "pairs": [
                {"cheap": cheap, "strong": strong,
                 "confidence_sweep": confidence_sweep(stored_labels, matrix, groups["all"], cheap, strong),
                 "groups": {g: analyze_group(ids, matrix.arms, cheap, strong, matrix.routers[(cheap, strong)], limits)
                            for g, ids in groups.items()}}
                for cheap, strong in matrix.pairs
            ],
        }
    return report


def confidence_sweep(labels: dict, matrix: Matrix, ids: list[str], cheap: str, strong: str) -> dict:
    curves = {}
    for name, rows in labels.items():
        points = []
        for threshold in SWEEP:
            if matrix.key == "clean_dev":
                arm = clean.evaluate_classifier_at_threshold(rows, matrix.arms, ids, threshold, "2_tiers")
            else:
                adjusted = {
                    cid: row | {"status": "success" if row.get("confidence") is not None
                                and row["confidence"] >= threshold else "low_confidence"}
                    if row.get("status") in ("success", "low_confidence") else row
                    for cid, row in rows.items()
                }
                arm = classifier_strategy(adjusted, matrix.arms, ids, cheap, strong)
            result = measured(arm, ids, strong, [])
            points.append({"threshold": threshold, "correct": result["correct"], "scored": result["scored_cases"],
                           "accuracy": result["accuracy"], "total_cost_usd": result["total_cost_usd"],
                           "cost_cases": result["total_cost_cases"], "cases": len(ids),
                           "classifier_fallback_rate": result["classifier_fallback_rate"],
                           "strong_share": result["p_strong"]})
        curves[name] = points
    return curves


def number(value, digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}".rstrip("0").rstrip(".")


def percent(value: float | None) -> str:
    return "—" if value is None else f"{number(value * 100)}%"


def usd(value: str | float | Decimal | None) -> str:
    return "—" if value is None else number(Decimal(str(value)), 7)


def score_interval(summary: dict) -> str:
    interval = summary["wilson95"] or summary.get("simulation95_accuracy")
    if interval is None:
        return "—"
    return f"{percent(interval[0])} đến {percent(interval[1])}"


def delta_text(pair: dict | None) -> str:
    if pair is None:
        return "—"
    lo, hi = pair["bootstrap95"]
    point = pair["diff_left_minus_right"]
    delta = f"{number(point * 100)} [{number(lo * 100)}, {number(hi * 100)}]" if point is not None else "—"
    return f"{delta} · {pair['scored_pairs']}/{pair['cases']}"


def mark(status: bool | None) -> str:
    return "Thiếu dữ liệu" if status is None else ("Đạt" if status else "Chưa đạt")


def render_group(domain: str, group: dict) -> list[str]:
    title = "Gộp chung" if domain == "all" else domain
    count = group["cases"]
    only = group["strong_only"]
    output = [
        f"#### {title} · {count} ca",
        "",
        f"Chỉ model mạnh đúng {only['count']} ca trên {only['coverage']}/{count} ca xác định được. "
        f"Dư địa oracle cặp so với cheap {delta_text(group['headroom_pair'])}, "
        f"oracle mọi model {delta_text(group['headroom_all'])}.",
        "",
        "| Nhánh | Đúng/chấm được | Khoảng 95% | USD (ca có phí) | USD/câu đúng | Gọi strong | PGR (ca) | Bắt ca strong-only | Pareto |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for name, row in group["arms"].items():
        status = "—" if row["pareto"] is None else ("Có" if row["pareto"] else "Không")
        pgr = f"{number(row['pgr'])} ({row['pgr_cases']})"
        if row["pgr_note"]:
            pgr += f" · {row['pgr_note']}"
        output.append(
            f"| `{name}` | {number(row['correct'])}/{row['scored_cases']} | {score_interval(row)} | "
            f"{usd(row['total_cost_usd'])} ({row['total_cost_cases']}/{count}) | {usd(row['cost_per_correct_usd'])} | "
            f"{percent(row['p_strong'])} | {pgr} | "
            f"{number(row['strong_only_caught'])}/{only['count']} | {status} |"
        )
    output += [
        "",
        "Delta tính theo điểm phần trăm. Mỗi ô ghi ước lượng [bootstrap 95%] · số cặp/tổng số ca.",
        "",
        "| Nhánh | Delta vs cheap | Delta vs strong | Delta vs random cùng p |",
        "| --- | --- | --- | --- |",
    ]
    for arm, pairs in group["paired"].items():
        output.append(
            f"| `{arm}` | {delta_text(pairs['cheap'])} | {delta_text(pairs['strong'])} | "
            f"{delta_text(pairs.get('random'))} |"
        )
    output += [
        "",
        "| Router | Đối chứng random | Tiết kiệm vs strong | Fallback classifier | G-Core | B | C |",
        "| --- | --- | ---: | ---: | --- | --- | --- |",
    ]
    for arm, claims in group["claims"].items():
        row = group["arms"][arm]
        saving = row["cost_saving_vs_strong"]
        rate = row["classifier_fallback_rate"]
        fallback = percent(rate)
        if rate is not None and rate > .20:
            fallback += f" · {row['classifier_fallback_cases']}/{row['calls']} ca (>20%)"
        output.append(
            f"| `{arm}` | `{claims['random_reference'] or '—'}` | {percent(saving)} | "
            f"{fallback} | {mark(claims['G-Core'])} | {mark(claims['B'])} | {mark(claims['C'])} |"
        )
    return [*output, ""]


def matrix_conclusion(matrix: dict) -> list[str]:
    lines = []
    for pair in matrix["pairs"]:
        group = pair["groups"]["all"]
        results = group["claims"]
        rows = group["arms"]
        best = max((rows[name]["accuracy"] for name in results if rows[name]["accuracy"] is not None), default=None)
        best_names = [
            f"`{name}` ({rows[name]['correct']}/{rows[name]['scored_cases']})"
            for name in results if best is not None and rows[name]["accuracy"] == best
        ]
        cheap_row, strong_row = rows["always_cheap"], rows["always_strong"]
        best_text = ", ".join(best_names) if best_names else "thiếu số đo router"
        lines.append(
            f"- **{pair['cheap']} / {pair['strong']}** Always-cheap {cheap_row['correct']}/{cheap_row['scored_cases']}, "
            f"always-strong {strong_row['correct']}/{strong_row['scored_cases']}. Cao nhất trong các router là {best_text}."
        )
        frontier = [name for name, row in rows.items() if row["pareto"] is True]
        frontier_text = ", ".join(f"`{name}`" for name in frontier) if frontier else "chưa xác định"
        router_note = "" if set(frontier) & results.keys() else " Không có router nào trên biên."
        lines.append(f"- **Biên Pareto {pair['cheap']} / {pair['strong']}** gồm {frontier_text}.{router_note}")
        for claim in ("G-Core", "B", "C"):
            passing = [f"`{name}`" for name, checks in results.items() if checks[claim] is True]
            statuses = "đạt ở " + ", ".join(passing) if passing else "chưa có router đạt"
            missing = sum(checks[claim] is None for checks in results.values())
            coverage_note = f" Có {missing} router thiếu dữ liệu." if missing else ""
            lines.append(f"- **{pair['cheap']} / {pair['strong']} · {claim}** {statuses}.{coverage_note}")
    return lines


def compare_matrix_claims(matrices: dict) -> list[str]:
    verdicts = {}
    for matrix in matrices.values():
        checks = [result for pair in matrix["pairs"] for result in pair["groups"]["all"]["claims"].values()]
        verdicts[matrix["title"]] = {
            claim: True if any(row[claim] is True for row in checks) else
            (False if checks and all(row[claim] is False for row in checks) else None)
            for claim in ("G-Core", "B", "C")
        }
    differences = []
    for claim in ("G-Core", "B", "C"):
        passing = [name for name, checks in verdicts.items() if checks[claim] is True]
        failing = [name for name, checks in verdicts.items() if checks[claim] is False]
        if passing and failing:
            differences.append(
                f"- **{claim}** Có router đạt trên {', '.join(passing)}. Chưa có router đạt trên {', '.join(failing)}."
            )
    return differences or ["Chưa có luận điểm nào cho kết quả ngược nhau giữa các ma trận đủ dữ liệu."]


def source_link(source: str, output_dir: Path) -> str:
    path = Path(source) / "report.json"
    try:
        relative = Path(os.path.relpath(path.resolve(), output_dir.resolve())).as_posix()
    except ValueError:
        return f"Ma trận gốc `{source}`"
    return f"[Ma trận gốc](<{relative}>)"


def render_markdown(report: dict, output_dir: Path) -> str:
    limits = report["thresholds"]
    lines = [
        "# Router có đáng hơn always-cheap hoặc always-strong?",
        "",
        "**Đối chiếu lịch sử.** Phát lại nhãn và điểm từ hai ma trận đã lưu. "
        "Phí router cộng phí sinh và phí classifier có usage. Kết quả không phải bằng chứng hồi quy production.",
        "",
        "## Ngưỡng chốt trước ngày 01/12/2026",
        "",
        "- **G-Core** Trên held-out mới, chất lượng ≥ Fixed-strong − 5 điểm phần trăm và tổng chi phí "
        "kể cả phí router ≤ 70% Fixed-strong. Chênh lệch chất lượng dùng ước lượng điểm trên đủ cặp chấm được. "
        "Phép so chi phí cần đủ số đo cả hai nhánh.",
        "- Kèm Fixed-cheap, Rules-only, Classifier v1, random cùng tỷ lệ chọn strong, Pareto với oracle "
        "và tỷ lệ fallback. Bảng tách riêng tỷ lệ fallback classifier trên 20%. Ma trận replay không có "
        "chuỗi fallback của generator.",
        "",
        "## Phương pháp",
        "",
        f"- **B** Cận dưới của delta so với cheap > {percent(limits['min_cheap_delta'])}.",
        f"- **C** Cận dưới của delta so với random cùng p > {percent(limits['min_random_delta'])}.",
        "- Held-out dùng trạng thái nhãn và quy tắc runner ngày 25/11. Clean dev dùng policy `2_tiers`, "
        "thử ngưỡng 0,60 và 0,70 cho classifier. Rules-only dùng cùng hai tuyến, đưa nhãn chưa xác định về strong.",
        "- Mỗi app và mỗi router có p riêng theo tỷ lệ chọn strong trên ca đã chọn model. "
        "Độ chính xác và chi phí kỳ vọng của random được tính giải tích. Khoảng 95% của random được mô phỏng "
        f"trên cùng tập ca qua {format(ROUNDS, ',').replace(',', '.')} lượt, seed `{SEED}` (xem JSON). "
        "KTC Wilson 95% áp dụng cho số câu đúng quan sát được.",
        "- Bootstrap theo cặp chỉ dùng phần có điểm ở cả hai nhánh. Với random, bootstrap lấy mẫu lại các ca "
        "và so router với xác suất đúng của random trên từng ca. Phép so dùng chất lượng kỳ vọng, nên khoảng tin "
        "cậy không tính độ dao động của chính lượt chọn ngẫu nhiên. Ca lỗi provider, chưa chạy và chưa chấm bị loại.",
        f"- PGR tính trên các ca có điểm ở router, cheap và strong. Nếu strong hơn cheap dưới {PGR_MIN_GAP} câu, "
        f"PGR ghi «—» với ghi chú «{PGR_SMALL_GAP}». "
        "Oracle lấy câu đúng rẻ nhất theo phí sinh ghi nhận. Nếu mọi model đều sai, oracle chọn lượt sai rẻ nhất. "
        "Nếu thiếu điểm ở một model và chưa biết lượt đúng, ca oracle để trống.",
        "- Biên Pareto chỉ xét nhánh đủ điểm và đủ phí. Điểm trong SVG dùng USD/1.000 lượt từ phí bình quân trên "
        "ca có số đo. Điểm rỗng có độ phủ thiếu và nằm ngoài phép xét biên. Oracle là mốc lý thuyết được xét cùng các nhánh.",
        "",
    ]
    for key, matrix in report["matrices"].items():
        lines += [f"## {matrix['title']}", "", f"[Biểu đồ Pareto](pareto_{key}.svg) · "
                  f"{source_link(matrix['source'], output_dir)}", "",
                  "### Kết luận nháp trên tập gộp", "", *matrix_conclusion(matrix), ""]
        for pair in matrix["pairs"]:
            lines += [f"### Cheap `{pair['cheap']}` · Strong `{pair['strong']}`", ""]
            for domain, group in pair["groups"].items():
                lines.extend(render_group(domain, group))
    lines += [
        "## Đối chiếu kết quả giữa hai ma trận",
        "",
        "Dựa trên kết quả gộp, một luận điểm được xem là đạt ở ma trận nếu có ít nhất một router đạt.",
        "",
        *compare_matrix_claims(report["matrices"]),
        "",
        "## Giới hạn",
        "",
        "- Hai mẫu chỉ có 60–64 câu. Từng app chỉ có 30–32 câu, nên khoảng tin cậy rộng hơn.",
        "- Bộ model và đơn giá thuộc lượt đo cũ. Các bảng phản ánh ma trận, nhãn và usage đã lưu.",
        "- Held-out 64 loại các ca có tool và rubric. Rubric Clean dev dùng GPT-4o chưa hiệu chuẩn.",
        "- Chưa có router embedding trong hai ma trận. Oracle cần biết kết quả của từng model trước khi chọn tuyến.",
        "",
    ]
    return "\n".join(lines)


def render_svg(matrix: dict) -> str:
    points = []
    curves = []
    for pair_index, pair in enumerate(matrix["pairs"]):
        for name, row in pair["groups"]["all"]["arms"].items():
            if row["accuracy"] is not None and row["total_cost_cases"]:
                cost = float(Decimal(row["total_cost_usd"]) * 1000 / row["total_cost_cases"])
                points.append((pair_index, name, cost, row["accuracy"], row["pareto"]))
        for name, sweep in pair["confidence_sweep"].items():
            series = [
                (point["threshold"], float(Decimal(point["total_cost_usd"]) * 1000 / point["cost_cases"]),
                 point["accuracy"])
                for point in sweep if point["cost_cases"] and point["accuracy"] is not None
            ]
            if series:
                curves.append((pair["cheap"], name, series))

    width, height = 1140, max(530, 145 + 23 * (len(points) + len(curves)))
    x0, x1, y0, y1 = 88, 660, 90, height - 100
    coordinates = [(point[2], point[3]) for point in points]
    coordinates += [(cost, accuracy) for _, _, series in curves for _, cost, accuracy in series]
    max_cost = max(1., max((cost for cost, _ in coordinates), default=1.) * 1.08)
    min_accuracy = max(0., min((accuracy for _, accuracy in coordinates), default=0.) - .08)

    def x(cost: float) -> float:
        return x0 + cost / max_cost * (x1 - x0)

    def y(accuracy: float) -> float:
        return y1 - (accuracy - min_accuracy) / (1 - min_accuracy) * (y1 - y0)

    def label(px, py, value, *, size=13, anchor="start", color="#182a3f", weight="400"):
        return (f'<text x="{px:.2f}" y="{py:.2f}" font-size="{size}" text-anchor="{anchor}" '
                f'fill="{color}" font-weight="{weight}">{escape(str(value))}</text>')

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">',
        f'<title id="title">Chi phí và độ chính xác · {escape(matrix["title"])}</title>',
        '<desc id="desc">Các nhánh trên tập gộp. Đường đứt nối cheap và strong, đi qua các đối chứng ngẫu nhiên.</desc>',
        f'<rect width="{width}" height="{height}" fill="#fff"/>',
        '<g font-family="system-ui, sans-serif">',
        label(30, 39, f'Chi phí và độ chính xác · {matrix["title"]}', size=24, weight="650"),
    ]
    for step in range(6):
        cost = max_cost * step / 5
        acc = min_accuracy + (1 - min_accuracy) * step / 5
        lines += [
            f'<path d="M{x(cost):.2f} {y0}V{y1} M{x0} {y(acc):.2f}H{x1}" stroke="#d9e2ec"/>',
            label(x(cost), y1 + 21, number(cost), anchor="middle"),
            label(x0 - 10, y(acc) + 4, percent(acc), anchor="end"),
        ]
    lines += [
        f'<path d="M{x0} {y0}V{y1}H{x1}" fill="none" stroke="#182a3f"/>',
        label((x0 + x1) / 2, y1 + 49, "Chi phí · USD/1.000 request", anchor="middle", weight="650"),
        '<text x="20" y="242" transform="rotate(-90 20 242)" fill="#182a3f" font-size="13">Độ chính xác</text>',
        label(700, 76, "Điểm và nhánh tương ứng", weight="650"),
    ]
    colors = ("#005f81", "#934513")
    for j, pair in enumerate(matrix["pairs"]):
        bases = {name: (x(cost), y(acc)) for p, name, cost, acc, _ in points
                 if p == j and name in ("always_cheap", "always_strong")}
        if len(bases) == 2:
            left, right = bases["always_cheap"], bases["always_strong"]
            lines.append(f'<path d="M{left[0]:.2f} {left[1]:.2f}L{right[0]:.2f} {right[1]:.2f}" '
                         f'stroke="{colors[j]}" stroke-dasharray="5 5" fill="none"/>')

    palette = ("#7253a2", "#15756c", "#ae3652", "#956419", "#4967ba", "#47652d")
    for index, (cheap, name, series) in enumerate(curves):
        color = palette[index % len(palette)]
        coords = " ".join(f"{x(cost):.2f},{y(accuracy):.2f}" for _, cost, accuracy in series)
        title = escape(f"{name} · {cheap}")
        lines.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="2"><title>{title}</title></polyline>')
        for threshold, cost, accuracy in series:
            tooltip = escape(f"{name} · {cheap} · confidence {threshold:.2f} · {percent(accuracy)} · {number(cost)} USD")
            lines.append(f'<circle cx="{x(cost):.2f}" cy="{y(accuracy):.2f}" r="3" fill="{color}">'
                         f'<title>{tooltip}</title></circle>')
        lines.append(label(700, 102 + 23 * (len(points) + index), f"Quét {name} · {cheap}", color=color))

    # Nhãn số ở vùng đồ thị, tên đầy đủ kèm chi phí và quality trong chú giải.
    # Các điểm trùng vị trí dùng chung nhãn số để vẫn nằm trên đúng tọa độ.
    positions: dict[tuple[float, float], list[int]] = {}
    for index, (j, name, cost, acc, frontier) in enumerate(points, start=1):
        px, py = x(cost), y(acc)
        positions.setdefault((round(px, 1), round(py, 1)), []).append(index)
        fill = "#fff" if frontier is None else (colors[j] if frontier else "#d9e2ec")
        tooltip = escape(f"{name} · {number(cost)} USD/1.000 · {percent(acc)}")
        lines.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="5" fill="{fill}" stroke="{colors[j]}">'
                     f'<title>{tooltip}</title></circle>')
        main_pair = matrix["pairs"][j]["cheap"]
        tag = f" · {main_pair}" if len(matrix["pairs"]) > 1 else ""
        lines.append(label(700, 79 + 23 * index, f"{index}. {name}{tag} · {number(cost)} USD · {percent(acc)}",
                           size=12, color=colors[j]))
    for (px, py), indices in positions.items():
        lines.append(label(px + 7, py - 6, "/".join(map(str, indices)), size=10))
    lines.append(label(30, height - 25, "Màu đậm: Pareto · Điểm rỗng: thiếu độ phủ · Nét đứt: random@p", size=12))
    return "\n".join([*lines, "</g>", "</svg>", ""])


def prepare_output(out: Path) -> None:
    root = out.resolve()
    protected = (heldout.OUT.resolve(), clean.DEFAULT_OUT.resolve())
    if any(root == source or root.is_relative_to(source) for source in protected):
        raise ValueError("Chọn thư mục output bên ngoài ma trận đầu vào")
    own_report = out / "report.json"
    outputs = (own_report, out / "REPORT.md", out / "pareto_heldout64.svg", out / "pareto_clean_dev.svg")
    if any(path.is_symlink() for path in outputs):
        raise ValueError("Output không được dùng liên kết tượng trưng")
    if any(path.exists() for path in outputs):
        if not own_report.is_file() or json.loads(own_report.read_text(encoding="utf-8")).get("schema") != REPORT_SCHEMA:
            raise ValueError("Chọn thư mục output mới để giữ nguyên báo cáo đã có")
    out.mkdir(parents=True, exist_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    defaults = DraftThresholds()
    parser.add_argument("--min-cheap-delta", type=float, default=defaults.min_cheap_delta)
    parser.add_argument("--min-random-delta", type=float, default=defaults.min_random_delta)
    args = parser.parse_args(argv)
    limits = DraftThresholds(min_cheap_delta=args.min_cheap_delta, min_random_delta=args.min_random_delta)
    if not (-1 <= limits.min_cheap_delta <= 1 and -1 <= limits.min_random_delta <= 1):
        parser.error("Delta thuộc [−1, 1]")
    out = args.output_dir
    try:
        prepare_output(out)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    report = build_report(limits)
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "REPORT.md").write_text(render_markdown(report, out), encoding="utf-8")
    for matrix_key, matrix in report["matrices"].items():
        (out / f"pareto_{matrix_key}.svg").write_text(render_svg(matrix), encoding="utf-8")
    print(out / "REPORT.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
