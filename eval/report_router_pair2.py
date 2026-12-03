"""Render the aggregate dev report without loading prompts or making model calls."""

from __future__ import annotations

import argparse
import csv
import json
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path

from eval.router_pair2_metrics import ROUTERS, STRATEGIES
from eval.router_pair2_selection import COST_FAILED, ELIGIBLE, QUALITY_FAILED

N1_LABELS = {
    ELIGIBLE: "đạt N1",
    QUALITY_FAILED: "không đạt biên chất lượng",
    COST_FAILED: "không đạt chi phí",
}


def _number(value: float | str | None, decimals: int = 2) -> str:
    return "N/A" if value is None else f"{Decimal(str(value)):.{decimals}f}"


def _latency(row: dict) -> str:
    return " / ".join(_number(row[key], 0) for key in ("p50_ms", "p95_ms"))


def _interval(values: list[float | None] | None) -> str:
    if not values or values[0] is None or values[1] is None:
        return "N/A"
    low, high = (Decimal(str(value)) * 100 for value in values)
    return f"[{low.quantize(Decimal('.01'), rounding=ROUND_FLOOR):+.2f}, " \
        f"{high.quantize(Decimal('.01'), rounding=ROUND_CEILING):+.2f}]"


def cost_projection(report: dict, count: int = 100) -> dict[str, Decimal | None]:
    results = report["strategies"]
    return {
        name: Decimal(results[name]["cost_usd"]) * count / results[name]["cases"]
        if results[name]["cases"] and results[name]["cost_cases"] == results[name]["cases"] else None
        for name in STRATEGIES
    }


def _curve_label(row: dict) -> str:
    if row["threshold"] is None:
        return f"`{row['strategy']}`"
    threshold = f"{row['threshold']:.2f}"
    details = f"T={threshold}, medium → {row['medium']}" if row["medium"] else f"τ={threshold}"
    if row["k"]:
        details += f", k={row['k']}"
    return f"`{row['strategy']}` ({details})"


def _curve_summary(report: dict) -> list[str]:
    rows = report["curve"]
    lines = [
        "### N2 · Đường cong chất lượng–chi phí",
        "",
        "[CSV](QUALITY_COST_CURVE.csv) ghi từng ngưỡng, k, ánh xạ medium và baseline random 10–90%. "
        "`pareto_family` so trong từng họ, `pareto_practical` so trên mọi cấu hình và baseline triển khai được, "
        "`pareto_all` tính thêm Oracle.",
        "",
        "| Họ | Cấu hình quét | Đạt G-Core | Đạt N1 |",
        "| --- | ---: | ---: | ---: |",
    ]
    for family in report["selected"]:
        points = [row for row in rows if row["strategy"] == family]
        lines.append(f"| `{family}` | {len(points)} | {sum(row['g_core'] for row in points)} "
                     f"| {sum(row['eligible_n1'] for row in points)} |")
    passes = [_curve_label(row) for row in rows if row["g_core"]]
    lines += ["", "Đạt G-Core gồm " + (", ".join(passes) if passes else "0 cấu hình") + ".", ""]
    unique = {}
    for row in rows:
        if row["pareto_practical"]:
            unique.setdefault((row["cost_pct_strong"], row["accuracy_pct"]), []).append(_curve_label(row))
    lines += ["| Cấu hình đại diện mỗi điểm Pareto thực dụng | Cấu hình trùng điểm | Chi phí % strong | Accuracy % |",
              "| --- | ---: | ---: | ---: |"]
    for (cost, accuracy), labels in sorted(unique.items(), key=lambda item: Decimal(item[0][0])):
        lines.append(f"| {labels[0]} | {len(labels) - 1} | {_number(cost)} | {_number(accuracy)} |")
    return lines


def render(report: dict, ledger: dict, lock_sha: str | None, preflight: str) -> str:
    results = report["strategies"]
    lines = [
        "# Pair 2 · Gemini 3.5 Flash-Lite và GPT-5.4",
        "",
        f"Dev Clean v2 · {report['cohort']}/{report['input_cases']} ca đối chiếu · "
        f"fold sizes {report['fold_sizes']} · `reference-v2` · judge tắt.",
        "",
        "## M1–M2 · Usage Flash-Lite và độ phủ dev",
        "",
        "Đính chính giá. Các lượt Flash-Lite dùng bảng giá chung trước đây ghi 0,10/0,40 USD "
        "mỗi triệu input/output token. Giá Standard đã xác minh ngày 02/12/2026 là 0,30/2,50 USD. "
        "Pair 2 đã dùng giá Standard ở hai sổ dev. Lượt 1 Fixed-Luna và held-out v1 dùng cặp khác, "
        "nên đính chính giá không ảnh hưởng kết quả đó. [Giá chính thức](https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite)",
        "",
        "| Loại chấm | Ghi nhận / dự kiến | Có văn bản | Kết thúc length | Lỗi provider cuối | Đúng / chấm được |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, row in report["matrix"]["gemini_flash_lite"]["grading"].items():
        lines.append(f"| {name} | {row['observed']}/{row['expected']} | {row['text']} | {row['length']} | "
                     f"{row['errors']} | {row['correct']}/{row['scored']} |")
    lines += [
        "",
        f"Sổ mới dùng chung trần 0,10 USD · quyết toán `${ledger['settled_usd']}` · chờ đối soát "
        f"`${ledger['pending_usd']}` · tổng cam kết `${ledger['committed_usd']}` qua {ledger['calls']} lượt gọi. "
        "Flash-Lite và embedding chạy ở hai tiến trình riêng. GPT-5.4 và nhãn H2 dùng lại.",
        "",
        "| Ma trận dev | Dự phòng USD (lượt) | Phí lỗi/retry đã quyết toán USD |",
        "| --- | ---: | ---: |",
    ]
    for arm, row in (report["matrix"] | report["classifier_overhead"]).items():
        lines.append(f"| `{arm}` | {_number(row['pending_usd'], 8)} ({row['pending_calls']}) "
                     f"| {_number(row['error_retry_usd'], 8)} |")
    usage = report["gemini_usage"]
    thinking_cost = Decimal(usage["thinking_tokens"]) * Decimal("2.50") / 1_000_000
    lines += [
        "",
        f"SDK ghi nhận **{usage['thinking_tokens']:,} thinking token** "
        f"và {usage['completion_tokens']:,} output token trong {usage['responses_with_usage']} phản hồi M2 có usage. "
        f"{usage['responses_with_thinking']} phản hồi có thinking token dương. "
        f"Thinking token thuộc tổng output của SDK, tương đương `${thinking_cost:.8f}` ở giá 2,50 USD/1M token. "
        "Các bản ghi trước M2 lưu tổng output token, thiếu trường tách riêng thinking. Cấu hình reasoning giữ nguyên.",
        "",
    ]
    if historical := report["historical_flash_lite"]:
        lines += [
            "| Flash-Lite · USD trung bình trên cùng ID thành công | Số ca | 01/12 giá sổ | 01/12 tính giá Pair 2 | Pair 2 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for method, row in historical.items():
            lines.append(
                f"| {method} | {row['matched']} | {_number(row['dec01_usd'], 8)} "
                f"| {_number(row['dec01_repriced_usd'], 8)} | {_number(row['pair2_usd'], 8)} |"
            )
        lines += ["", "Giá ma trận 01/12 là 0,10/0,40 USD mỗi triệu input/output token. "
                  "Cột quy đổi dùng giá Pair 2 0,30/2,50 USD trên cùng usage để đối chiếu lượng token.", ""]
    if report["cohort"] != report["input_cases"]:
        lines += ["Replay dùng các ca có kết quả ở cả hai model.", ""]
    lines += [
              "## M3 · So sánh trên dev", "",
              "| Strategy | Đúng / tổng (%) | USD (% strong) | Chi phí cũ (sổ) USD | "
              "Phí router USD | p50 / p95 ms | % strong | G-Core "
              "| CI 95% vs strong (điểm %) | CI 95% vs random cùng tỷ lệ (điểm %) |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |"]
    for name in (*STRATEGIES, "random_50", "oracle", *(f"random_same_share/{name}" for name in ROUTERS)):
        row = results[name]
        gate = row["g_core"] if row["g_core"] is not None else row["cohort_g_core"]
        gate = "N/A" if gate is None else ("PASS" if gate else "FAIL") + ("*" if row["g_core"] is None else "")
        lines.append(
            f"| `{name}` | {row['correct']:.8g}/{row['cases']} ({_number(row['accuracy_pct'])}%) "
            f"| {_number(row['cost_usd'], 6)} ({_number(row['cost_pct_strong'])}%) "
            f"| {_number(row['old_cost_usd'], 6)} "
            f"| {_number(row['router_cost_usd'], 6)} | {_latency(row['latency'])} "
            f"| {_number(row['strong_share_pct'])} | {gate} | {_interval(row['bootstrap_vs_strong'])} "
            f"| {_interval(row['bootstrap_vs_random_same_share'])} |"
        )
    winners = [name for name in ROUTERS if results[name]["beats_random_same_share"]]
    lines += [
        "",
        "Cận dưới CI lớn hơn 0 so với random cùng tỷ lệ strong ở "
        + (", ".join(f"`{name}`" for name in winners) if winners else "0 router") + ".",
        "",
        "CI là bootstrap theo ca ghép cặp. Random dùng kỳ vọng đúng và phí trên hai kết quả fixed từng ca, "
        "với tỷ lệ strong cố định. Phân vị latency random lấy từ phân phối hỗn hợp có trọng số. "
        "Lỗi provider đã gửi tính là sai. Ca thiếu một lượt fixed bị loại khỏi cohort.",
        "",
        "G-Core yêu cầu chênh điểm với strong ≥ −5 điểm phần trăm và chi phí ≤ 70% strong trên đủ ca. "
        "N1 chọn trong biên −3 điểm phần trăm, chi phí tối đa 65% strong và gửi strong trên 0%. "
        "Chọn theo số đúng, sau đó theo chi phí. Nếu hết ứng viên trong biên, chọn ca đúng nhiều nhất "
        "trong phần còn dưới trần và ghi lý do trong lock. Lượt N1–N4 chỉ replay offline với phí API 0 USD.",
        "",
        "Chi phí tính theo usage của lượt thành công được dùng cho kết quả mỗi ca. Chi phí cũ dùng công thức sổ "
        "trên cùng ca và cùng lựa chọn tuyến. Dự phòng và phí lỗi/retry đã quyết toán được ghi ở bảng riêng. "
        "Latency replay cộng lượt sinh đã đo với classifier H2. Hai router cục bộ không có lượt API riêng.",
        "",
    ]
    if report["cohort"] != report["input_cases"]:
        lines += [
            "G-Core có dấu * chỉ áp công thức cho phần có đủ cặp, chưa đủ dữ liệu để kết luận cho 278 ca. "
            "Do thứ tự chạy, phần có kết quả có tỷ trọng tool cao hơn toàn tập.",
            "",
        ]
    for name, selected in report["selected"].items():
        config = selected["config"]
        config_details = (
            f"T={config['confidence_threshold']:.2f}, medium → {config['routes']['medium']}"
            if config["kind"] == "llm" else f"τ={config['threshold']:.2f}"
            + (f", k={config['k']}" if config["k"] else "")
        )
        status = N1_LABELS[selected["selection_status"]]
        lines.append(f"- `{name}` · {config_details} · {status} · SHA‑256 `{selected['sha256']}`.")
    timing = report["embedding_sample"]
    lines += [
        "",
        f"Embedding dùng {timing['measured']}/{timing['sent']} lượt mẫu có latency, p50/p95 qua client và sổ "
        f"**{_latency(timing)} ms**. Latency đầu-cuối trong bảng là ước tính bằng cách ghép latency sinh từng ca "
        "với phân phối latency đo được theo loại chấm.",
        "",
        "### Accuracy theo loại chấm",
        "",
        "| Strategy | JSON | Reference | Tool |",
        "| --- | ---: | ---: | ---: |",
    ]
    for name in STRATEGIES:
        segments = report["by_grading"][name]
        items = [f"{row['correct']}/{row['cases']} "
                 f"({_number(Decimal(row['correct']) * 100 / row['cases'] if row['cases'] else None)}%)"
                 for row in (segments[method] for method in ("json", "reference", "tool"))]
        lines.append(f"| `{name}` | " + " | ".join(items) + " |")
    lines += ["", *_curve_summary(report)]
    lines += [
        "", "## M4 · Ước phí 100 ca × 7 chiến lược", "",
        "| Strategy | USD theo usage |", "| --- | ---: |",
    ]
    projected = cost_projection(report)
    for name, amount in projected.items():
        lines.append(f"| `{name}` | {_number(amount, 6)} |")
    estimate = sum(projected.values(), Decimal(0)) if all(value is not None for value in projected.values()) else None
    lines += [
        f"| **Tổng** | **{_number(estimate, 6)}** |",
        "",
        "Ước lượng bằng chi phí trung bình từng ca đo được cho mỗi chiến lược nhân 100. "
        "Các baseline dùng hai kết quả fixed. Thành phần tool, độ dài câu trả lời và lỗi provider "
        "có thể làm tổng theo sổ của lượt thật thay đổi.",
        "",
        f"- SHA‑256 lock · `{lock_sha}`." if lock_sha else "- Chưa có lock đạt điều kiện.",
        f"- Preflight · {preflight}.",
        "- Chạy held-out · chưa thực hiện.",
    ]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--ledger-summary", required=True, type=Path)
    parser.add_argument("--lock-sha")
    parser.add_argument("--preflight", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--curve-csv", type=Path)
    args = parser.parse_args()
    report = json.loads(args.report.read_bytes())
    text = render(report, json.loads(args.ledger_summary.read_bytes()), args.lock_sha, args.preflight)
    args.output.write_text(text, encoding="utf-8")
    if args.curve_csv is not None:
        rows = report["curve"]
        with args.curve_csv.open("w", encoding="utf-8", newline="") as saved:
            writer = csv.DictWriter(saved, fieldnames=list(rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    main()
