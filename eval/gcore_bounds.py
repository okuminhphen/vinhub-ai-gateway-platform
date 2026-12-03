"""Tính và công bố cận G-Core offline từ báo cáo và metadata của hai lượt held-out."""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path

ZERO = Decimal(0)
COST_LIMIT = Decimal(".70")
QUALITY_MARGIN_PP = Decimal(5)
FIXED = ("fixed_cheap", "fixed_strong")
STATUS_LABELS = {"pass": "Đạt", "fail": "Trượt", "undetermined": "Chưa xác định"}
REASONS = {
    "within_bounds": "Chất lượng đạt và phí tối đa nằm trong trần",
    "below_quality": "Chất lượng thấp hơn ngưỡng",
    "above_cost": "Phí đã biết vượt trần",
    "below_quality_and_above_cost": "Chất lượng thấp hơn ngưỡng và phí đã biết vượt trần",
    "straddles_cost": "Hai cận nằm hai phía của trần chi phí",
}


@dataclass(frozen=True)
class Call:
    id: str
    case: int
    strategy: str
    kind: str
    model: str
    reserved: Decimal
    actual: Decimal | None


@dataclass(frozen=True)
class Measurement:
    case: int
    strategy: str
    strong: bool
    reused: int
    status: str


@dataclass(frozen=True)
class CostBounds:
    lower: Decimal = ZERO
    upper: Decimal = ZERO
    missing_calls: int = 0


@dataclass(frozen=True)
class Gate:
    status: str
    reason: str
    delta_pp: Decimal
    lower_pct: Decimal | None
    upper_pct: Decimal | None


def add_costs(costs: Iterable[CostBounds]) -> CostBounds:
    lower, upper, missing = ZERO, ZERO, 0
    for cost in costs:
        lower += cost.lower
        upper += cost.upper
        missing += cost.missing_calls
    return CostBounds(lower, upper, missing)


def call_bounds(calls: Iterable[Call]) -> CostBounds:
    unique = {}
    for call in calls:
        if unique.setdefault(call.id, call) != call:
            raise ValueError("Cùng mã lượt gọi có dữ liệu sổ khác nhau")
    return add_costs(
        CostBounds(ZERO, call.reserved, 1) if call.actual is None else CostBounds(call.actual, call.actual)
        for call in unique.values()
    )


def evaluate_gate(correct: Decimal, strong_correct: Decimal, cases: int,
                  cost: CostBounds, fixed_strong: CostBounds) -> Gate:
    if cases <= 0:
        raise ValueError("Cần cohort có số ca dương")
    delta_pp = (correct - strong_correct) * 100 / cases
    lower_pct = cost.lower / fixed_strong.upper * 100 if fixed_strong.upper else None
    upper_pct = cost.upper / fixed_strong.lower * 100 if fixed_strong.lower else None
    below_quality = delta_pp < -QUALITY_MARGIN_PP
    above_cost = cost.lower > COST_LIMIT * fixed_strong.upper
    if below_quality:
        status, reason = "fail", "below_quality_and_above_cost" if above_cost else "below_quality"
    elif above_cost:
        status, reason = "fail", "above_cost"
    elif cost.upper <= COST_LIMIT * fixed_strong.lower:
        status, reason = "pass", "within_bounds"
    else:
        status, reason = "undetermined", "straddles_cost"
    return Gate(status, reason, delta_pp, lower_pct, upper_pct)


def strategy_bounds(calls: Iterable[Call], measurements: Iterable[Measurement], *, cheap: str, strong: str,
                    shared: bool) -> dict[tuple[int, str], CostBounds]:
    by_strategy = defaultdict(list)
    generation = defaultdict(list)
    for call in calls:
        if call.kind == "judge":
            continue
        by_strategy[call.case, call.strategy].append(call)
        if shared and call.kind == "generation":
            generation[call.case, call.model].append(call)
    result = {}
    for row in measurements:
        key = row.case, row.strategy
        owned = by_strategy.get(key, [])
        if shared and row.reused:
            group = generation[row.case, strong if row.strong else cheap]
            owned_ids = {call.id for call in owned}
            reused = [call for call in group if call.id not in owned_ids]
            # Metadata lịch sử có số hit nhưng thiếu payload hash hoặc ID nguồn. Chỉ gán nhóm khớp đủ lượt.
            if len(reused) != row.reused:
                raise ValueError("Không xác định đủ lượt sinh dùng chung từ metadata")
            owned = [*owned, *reused]
        if key in result:
            raise ValueError("Trùng số thứ tự ca trong một chiến lược")
        result[key] = call_bounds(owned)
    return result


def jsonl(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as source:
        for line in source:
            yield json.loads(line)


def read_calls(path: Path) -> list[Call]:
    reserves, settled = {}, {}
    for event in jsonl(path):
        kind = event["event"]
        if kind == "reserve" and event["call_id"] not in reserves:
            reserves[event["call_id"]] = event
        elif kind == "settle" and event["call_id"] in reserves and event["call_id"] not in settled:
            settled[event["call_id"]] = Decimal(event["actual"])
        elif kind != "limit":
            raise ValueError("Sổ có sự kiện không hợp lệ hoặc quyết toán trùng")
    return [
        Call(call_id, int(entry["case_number"]), entry["strategy"], entry["kind"], entry["model"],
             Decimal(entry["amount"]), settled.get(call_id))
        for call_id, entry in reserves.items()
    ]


def oracle_case(cheap: CostBounds, strong: CostBounds, cheap_correct: bool, strong_correct: bool) -> CostBounds:
    if cheap_correct != strong_correct:
        return cheap if cheap_correct else strong
    proof = min((cheap, strong), key=lambda cost: (cost.upper, cost.missing_calls))
    return CostBounds(min(cheap.lower, strong.lower), proof.upper, proof.missing_calls)


def weighted_fixed(cheap: CostBounds, strong: CostBounds, share: Decimal) -> CostBounds:
    if not ZERO <= share <= 1:
        raise ValueError("Tỷ lệ gửi strong nằm ngoài [0, 1]")
    other = 1 - share
    return CostBounds(cheap.lower * other + strong.lower * share, cheap.upper * other + strong.upper * share,
                      (cheap.missing_calls if other else 0) + (strong.missing_calls if share else 0))


def summarize(report: dict, calls: list[Call], measurements: list[Measurement]) -> dict:
    shared = report.get("generation_mode") == "shared_per_case_model"
    metrics = report["metrics"] if shared else report["automatic_metrics"]
    digest = report["test_sha256"]
    if re.fullmatch(r"[a-f0-9]{64}", digest) is None:
        raise ValueError("SHA tập thử không hợp lệ")
    ledger = report["ledger"]
    physical = call_bounds(calls)
    if physical != CostBounds(Decimal(ledger["settled_usd"]), Decimal(ledger["committed_usd"]),
                              int(ledger["pending_calls"])) or len(calls) != int(ledger["calls"]):
        raise ValueError("Sổ gốc không khớp báo cáo đã công bố")

    cases = report["automatic_cases"]
    candidate = report["candidate"]
    costs = strategy_bounds(calls, measurements, cheap=candidate["cheap"], strong=candidate["strong"], shared=shared)
    statuses = {(row.case, row.strategy): row.status for row in measurements}
    by_strategy = defaultdict(set)
    for case, strategy in costs:
        by_strategy[strategy].add(case)
    cohort = by_strategy["fixed_strong"]
    if (len(cohort) != cases or any(group != cohort for group in by_strategy.values())
            or not set(FIXED) <= by_strategy.keys() or not by_strategy.keys() <= metrics.keys()):
        raise ValueError("Tiến độ không đủ ca ghép cặp")
    if shared:
        reuses = defaultdict(int)
        for row in measurements:
            reuses[row.strategy] += row.reused
        if dict(reuses) != report["generation_reuses_by_strategy"]:
            raise ValueError("Số lượt dùng chung trong tiến độ lệch báo cáo")
    for name, group in by_strategy.items():
        if sum(statuses[case, name] == "correct" for case in group) != metrics[name]["correct"]:
            raise ValueError("Chất lượng trong tiến độ lệch báo cáo")

    totals = {name: add_costs(costs[case, name] for case in group) for name, group in by_strategy.items()}
    baseline = totals["fixed_strong"]
    totals["oracle" if shared else "oracle_pair"] = add_costs(
        oracle_case(costs[case, "fixed_cheap"], costs[case, "fixed_strong"],
                    statuses[case, "fixed_cheap"] == "correct", statuses[case, "fixed_strong"] == "correct")
        for case in cohort
    )
    for name, row in metrics.items():
        if name == "random_50" or name.startswith("random_same_share/"):
            share = Decimal(str(row["strong_share_pct"])) / 100
            totals[name] = weighted_fixed(totals["fixed_cheap"], baseline, share)

    strong_correct = Decimal(str(metrics["fixed_strong"]["correct"]))
    strategies = {}
    for name, row in metrics.items():
        cost = totals[name]
        correct = Decimal(str(row["correct"]))
        gate = evaluate_gate(correct, strong_correct, cases, cost, baseline)
        strategies[name] = {"cases": cases, "correct": correct, "accuracy_pct": correct * 100 / cases,
                            **asdict(cost), **asdict(gate)}
    return {"schema": "p135-g-core-bounds-v1", "test_sha256": digest, "automatic_cases": cases,
            "cost_limit_pct": COST_LIMIT * 100, "quality_margin_pp": QUALITY_MARGIN_PP, "strategies": strategies}


def format_row(name: str, row: dict) -> str:
    def pct(value):
        return f"{value:.2f}%" if value is not None else "—"

    return (f"| `{name}` | {row['correct'].normalize():f}/{row['cases']} ({pct(row['accuracy_pct'])}) | {row['delta_pp']:+.2f} "
            f"| {row['lower']:.8f} | {row['upper']:.8f} | {pct(row['lower_pct'])} | {pct(row['upper_pct'])} "
            f"| {row['missing_calls']} | {STATUS_LABELS[row['status']]} | {REASONS[row['reason']]} |")


def render(result: dict) -> str:
    lines = [
        "# Phụ lục G-Core theo cận chi phí",
        "",
        "Phụ lục đối chiếu số liệu tổng hợp với sổ ngân sách và metadata tiến độ. [Báo cáo gốc](REPORT.md) · [Dữ liệu phụ lục](g_core_bounds.json)",
        "",
        "Cận dưới cộng mọi khoản đã quyết toán thuộc chiến lược. Cận trên cộng thêm khoản giữ trước của từng lượt thiếu usage. "
        "Lượt sinh dùng chung được gán cho mỗi chiến lược đã dùng kết quả, một lần cho mỗi mã gọi trong chiến lược. "
        "Không cộng chi phí các chiến lược để suy ra phí thật của lượt benchmark.",
        "",
        "Đạt khi chất lượng kém Fixed-strong tối đa 5 điểm phần trăm và cận trên chi phí tối đa 70% đối chứng. "
        "Trượt khi chất lượng dưới ngưỡng hoặc cận dưới chi phí vượt 70%. "
        "Còn lại là chưa xác định. Cận trên phần trăm chia cho cận dưới của Fixed-strong. "
        "Cận dưới phần trăm chia cho cận trên của Fixed-strong. Trong cả hai lượt, Fixed-strong có đủ usage.",
        "",
        "Chi phí của các dòng random là kỳ vọng có trọng số. Oracle chọn từ hai đối chứng sau khi biết kết quả chấm. "
        "Số lượt thiếu usage ở dòng Oracle tính theo phương án dùng để chứng minh cận trên.",
        "",
        "| Chiến lược | Chất lượng | Δ so strong (đpt) | Cận dưới (USD) | Cận trên (USD) | Cận dưới (%) | Cận trên (%) | Lượt thiếu usage | G-Core | Lý do |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        *(format_row(name, row) for name, row in result["strategies"].items()),
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True, help="Bản report.json đã publish")
    parser.add_argument("--ledger", type=Path, required=True, help="Sổ budget_ledger.jsonl gốc")
    parser.add_argument("--progress", type=Path, required=True, help="Metadata progress.jsonl của cùng lượt")
    args = parser.parse_args()
    report = json.loads(args.report.read_bytes())
    measurements = [
        Measurement(row["case_number"], row["strategy"], row["selected_strong"], row.get("generation_reuses", 0),
                    row["status"]) for row in jsonl(args.progress) if row["automatic"]
    ]
    result = summarize(report, read_calls(args.ledger), measurements)
    output = args.report.parent
    (output / "g_core_bounds.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    (output / "G_CORE_BOUNDS.md").write_text(render(result), encoding="utf-8")
    comparison = ("llm_luna", "classifier_prod") if "llm_luna" in result["strategies"] else ("llm_best",)
    for name in comparison:
        print(format_row(name, result["strategies"][name]))


if __name__ == "__main__":
    main()
