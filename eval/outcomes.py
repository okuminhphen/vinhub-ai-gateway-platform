"""Thống kê chiến lược khi lượt chạy có thể thiếu dữ liệu.

Mỗi cặp (chiến lược, ca) có đúng một trạng thái: `correct`, `wrong`, `provider_error`, `unscored`
(có câu trả lời nhưng chưa có đáp án chấm), `egress_denied` hoặc `not_run`. Mỗi chỉ số báo kèm số ca đủ dữ liệu.
So sánh theo cặp chỉ dùng ca mà cả hai phía đều đã chấm được.
"""

from __future__ import annotations

import json
import math
import random
import sys
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

STATUSES = ("correct", "wrong", "provider_error", "unscored", "egress_denied", "not_run")
SCORED = ("correct", "wrong")


@dataclass(frozen=True)
class Outcome:
    status: str
    model: str | None = None
    generator_cost: Decimal | None = None
    classifier_cost: Decimal | None = None  # None khi chiến lược không dùng classifier hoặc thiếu usage
    latency_ms: int | None = None
    uses_classifier: bool = False
    classifier_fallback: bool = False


def read_rows(path: Path) -> dict[str, dict]:
    """Dòng cuối của mỗi case thắng. File chưa tồn tại nghĩa là mọi ca chưa chạy.

    Dòng ghi dở (tiến trình bị tắt giữa chừng) được bỏ qua và báo ra stderr: ca đó là chưa chạy,
    còn chi phí của lượt đã gửi vẫn nằm trong sổ ngân sách.
    """
    if not path.exists():
        return {}
    rows, damaged = {}, 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            rows[row["case_id"]] = row
        except (ValueError, KeyError, TypeError):
            damaged += 1
    if damaged:
        print(f"{path.name}: bỏ qua {damaged} dòng hỏng, tính là chưa chạy", file=sys.stderr)
    return rows


def append_row(path: Path, row: dict) -> None:
    """Ghi một dòng JSONL, không nối vào đuôi của dòng ghi dở trước đó."""
    torn = False
    if path.exists() and path.stat().st_size:
        with path.open("rb") as saved:
            saved.seek(-1, 2)
            torn = saved.read(1) != b"\n"
    with path.open("a", encoding="utf-8") as saved:
        saved.write(("\n" if torn else "") + json.dumps(row, ensure_ascii=False) + "\n")


def percentile(values, ratio):
    values = sorted(values)
    return values[max(0, math.ceil(len(values) * ratio) - 1)] if values else None


def bootstrap_diff(a: list[int], b: list[int], rounds: int = 10000, seed: int = 20261125) -> tuple:
    if not a:
        return (None, None)
    rng = random.Random(seed)
    n = len(a)
    diffs = []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        diffs.append(sum(a[i] - b[i] for i in idx) / n)
    diffs.sort()
    return (round(diffs[int(.025 * rounds)], 4), round(diffs[int(.975 * rounds)], 4))


def label_state(row: dict | None) -> str:
    """`label` (có nhãn), `failed` (classifier lỗi hoặc timeout), `egress_denied` hoặc `not_run`."""
    if row is None:
        return "not_run"
    if row.get("status") in ("success", "low_confidence"):
        return "label"
    if row.get("status") in ("egress_denied", "skipped"):
        return "egress_denied"
    return "failed"


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _total(values: list[Decimal | None]) -> tuple[str | None, int]:
    known = [value for value in values if value is not None]
    return (str(sum(known, Decimal(0))) if known else None), len(known)


def summarize(outcomes: dict[str, Outcome], ids: list[str]) -> dict:
    rows = [outcomes[i] for i in ids]
    counts = Counter(row.status for row in rows)
    scored = counts["correct"] + counts["wrong"]
    completed = scored + counts["provider_error"]
    ran = [row for row in rows if row.status not in ("not_run", "egress_denied")]
    generator_cost, generator_cases = _total([row.generator_cost for row in ran])
    classifier_rows = [row for row in ran if row.uses_classifier]
    classifier_cost, classifier_cases = _total([row.classifier_cost for row in classifier_rows])
    complete = [
        row.generator_cost + (row.classifier_cost if row.uses_classifier else 0)
        for row in ran
        if row.generator_cost is not None and (not row.uses_classifier or row.classifier_cost is not None)
    ]
    total_cost, total_cases = _total(complete)
    latencies = [row.latency_ms for row in rows if row.status in SCORED and row.latency_ms is not None]
    return {
        "cases": len(ids), **{status: counts[status] for status in STATUSES},
        "scored_cases": scored, "completed_cases": completed,
        "accuracy_on_scored": _ratio(counts["correct"], scored),
        "pass_on_completed": _ratio(counts["correct"], completed),
        "complete": counts["not_run"] == 0,
        "classifier_fallback_cases": sum(row.classifier_fallback for row in rows),
        "to_model": dict(Counter(row.model for row in rows if row.model)),
        "generator_cost_usd": generator_cost, "generator_cost_cases": generator_cases,
        "classifier_cost_usd": classifier_cost, "classifier_cost_cases": classifier_cases,
        "total_cost_usd": total_cost, "total_cost_cases": total_cases,
        "p50_ms": percentile(latencies, .5), "p95_ms": percentile(latencies, .95), "latency_cases": len(latencies),
    }


def compare(left: dict[str, Outcome], right: dict[str, Outcome], ids: list[str]) -> dict:
    pairs = [i for i in ids if left[i].status in SCORED and right[i].status in SCORED]
    a = [int(left[i].status == "correct") for i in pairs]
    b = [int(right[i].status == "correct") for i in pairs]
    completed = ("correct", "wrong", "provider_error")
    return {
        "cases": len(ids), "scored_pairs": len(pairs),
        "completed_pairs": sum(left[i].status in completed and right[i].status in completed for i in ids),
        "left_only": sum(x > y for x, y in zip(a, b)), "right_only": sum(y > x for x, y in zip(a, b)),
        "both": sum(x and y for x, y in zip(a, b)), "neither": sum(not x and not y for x, y in zip(a, b)),
        "diff_left_minus_right": round((sum(a) - sum(b)) / len(pairs), 4) if pairs else None,
        "bootstrap95": list(bootstrap_diff(a, b)),
    }


def strong_only_cases(cheap: dict[str, Outcome], strong: dict[str, Outcome], ids: list[str]) -> tuple[list[str], int]:
    """Ca chỉ model mạnh đúng, cùng số ca đủ dữ liệu ở cả hai model để xác định điều đó."""
    determinable = [i for i in ids if cheap[i].status in SCORED and strong[i].status in SCORED]
    return [i for i in determinable if cheap[i].status == "wrong" and strong[i].status == "correct"], len(determinable)


def build_report(
    strategies: dict[str, dict[str, Outcome]], ids: list[str], *, bases: tuple[str, ...],
    groups: dict[str, list[str]], cheap: dict[str, Outcome], strong: dict[str, Outcome],
) -> dict:
    only, determinable = strong_only_cases(cheap, strong, ids)
    report = {
        "cases": len(ids),
        "strong_only": {"cases": len(only), "determinable_cases": determinable, "case_ids": only},
        "strategies": {name: summarize(outcomes, ids) for name, outcomes in strategies.items()},
        "groups": {}, "paired": {},
    }
    for name, outcomes in strategies.items():
        # Bỏ lỡ nghĩa là đã định tuyến ca strong-only sang model khác model mạnh.
        routed = [i for i in only if outcomes[i].status not in ("not_run", "egress_denied")]
        report["strategies"][name]["strong_only"] = {
            "routed_cases": len(routed),
            "correct": sum(outcomes[i].status == "correct" for i in routed),
            "missed": sum(outcomes[i].status == "wrong" for i in routed),
            "provider_error": sum(outcomes[i].status == "provider_error" for i in routed),
        }
    for group, members in {**groups, "strong_only": only}.items():
        report["groups"][group] = {name: summarize(outcomes, members) for name, outcomes in strategies.items()}
    for base in bases:
        if base not in strategies:
            continue
        for name, outcomes in strategies.items():
            if name != base:
                report["paired"][f"{name} vs {base}"] = compare(outcomes, strategies[base], ids)
    return report
