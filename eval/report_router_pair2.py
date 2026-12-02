"""Render the aggregate dev report without loading prompts or making model calls."""

from __future__ import annotations

import argparse
import json
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path

from eval.router_pair2_metrics import ROUTERS, STRATEGIES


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


def cost_projection(report: dict, count: int = 100, *, include_reserves: bool = False) -> dict[str, Decimal | None]:
    results = report["strategies"]
    reserves = report["reserved_by_strategy"]
    return {
        name: (Decimal(results[name]["cost_usd"]) - (0 if include_reserves else Decimal(reserves[name])))
        * count / Decimal(str(results[name]["cost_cases"]))
        if results[name]["cost_cases"] else None
        for name in STRATEGIES
    }


def render(report: dict, ledger: dict, lock_sha: str | None, preflight: str) -> str:
    results = report["strategies"]
    lines = [
        "# Pair 2 · Gemini 3.5 Flash-Lite và GPT-5.4",
        "",
        f"Dev Clean v2 · {report['cohort']}/{report['input_cases']} ca đối chiếu · "
        f"fold sizes {report['fold_sizes']} · `reference-v2` · judge tắt.",
        "",
        "## L1 · Flash-Lite",
        "",
        "| Loại chấm | Ghi nhận / dự kiến | Có văn bản | Kết thúc length | Đúng / chấm được |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for name, row in report["matrix"]["gemini_flash_lite"]["grading"].items():
        lines.append(f"| {name} | {row['observed']}/{row['expected']} | {row['text']} | {row['length']} | "
                     f"{row['correct']}/{row['scored']} |")
    lines += ["", f"Sổ lượt này · quyết toán `${ledger['settled_usd']}` · chờ đối soát "
              f"`${ledger['pending_usd']}` · tổng cam kết `${ledger['committed_usd']}` "
              f"qua {ledger['calls']} lượt gọi. Tái dùng bản ghi GPT-5.4, Luna, Nano và embedding.",
              ""]
    if report["cohort"] != report["input_cases"]:
        lines += ["Flash-Lite dừng khi phần còn lại của trần L1 0,05 USD không đủ đặt trước cho lượt gọi tiếp theo.", ""]
    lines += [
              "## L2 · So sánh trên dev", "",
              "| Strategy | Đúng / tổng (%) | USD (% strong) | Phí router USD | p50 / p95 ms | % strong | G-Core "
              "| CI 95% vs strong (điểm %) | CI 95% vs random cùng tỷ lệ (điểm %) |",
              "| --- | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |"]
    for name in (*STRATEGIES, "random_50", "oracle", *(f"random_same_share/{name}" for name in ROUTERS)):
        row = results[name]
        gate = row["g_core"] if row["g_core"] is not None else row["cohort_g_core"]
        gate = "N/A" if gate is None else ("PASS" if gate else "FAIL") + ("*" if row["g_core"] is None else "")
        lines.append(
            f"| `{name}` | {row['correct']:.8g}/{row['cases']} ({_number(row['accuracy_pct'])}%) "
            f"| {_number(row['cost_usd'], 6)} ({_number(row['cost_pct_strong'])}%) "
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
        "Ba bản best dùng biên chọn dev −3 điểm phần trăm, loại tỷ lệ strong 0% và phá hòa bằng phí.",
        "",
        "Chi phí gồm usage theo giá Standard và dự phòng với lượt thiếu usage. Latency replay cộng lượt sinh "
        "đã đo với classifier H2. Hai router cục bộ không có lượt API riêng, thời gian xử lý cục bộ không "
        "được đo trong replay. Embedding cũ thiếu latency API, vì vậy latency đầu-cuối là N/A. "
        f"Riêng phần sinh của embedding_best có p50/p95 {_latency(report['generation_latency']['embedding_best'])} ms.",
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
        eligible = "đạt" if report["passes_dev_margin"][name] else "không đạt"
        lines.append(f"- `{name}` · {config_details} · {eligible} biên dev · SHA‑256 `{selected['sha256']}`.")
    lines += [
        "", "## L3 · Ước phí 100 ca × 7 chiến lược", "",
        "| Strategy | USD từ usage đã quyết toán | USD gồm dự phòng |", "| --- | ---: | ---: |",
    ]
    projected = cost_projection(report)
    conservative = cost_projection(report, include_reserves=True)
    for name, amount in projected.items():
        upper = conservative[name]
        lines.append(f"| `{name}` | {_number(amount, 6)} | {_number(upper, 6)} |")
    estimate = sum(projected.values(), Decimal(0)) if all(value is not None for value in projected.values()) else None
    estimate_with_reserves = sum(conservative.values(), Decimal(0)) if all(
        value is not None for value in conservative.values()
    ) else None
    lines += [
        f"| **Tổng** | **{_number(estimate, 6)}** | **{_number(estimate_with_reserves, 6)}** |",
        "",
        "Ước lượng bằng chi phí trung bình từng ca đo được cho mỗi chiến lược nhân 100. "
        "Các baseline tính từ kết quả fixed có sẵn nên không làm tăng phí. Cột usage là mức theo phần đã "
        "quyết toán và cột dự phòng tính thêm cận trên của các lượt chưa có usage trên dev. Thành phần tool "
        "và độ dài câu trả lời có thể làm phí lượt thật thay đổi.",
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
    args = parser.parse_args()
    text = render(json.loads(args.report.read_bytes()), json.loads(args.ledger_summary.read_bytes()),
                  args.lock_sha, args.preflight)
    args.output.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
