"""Render the IRT comparison and paid demo sections in the scale report."""

from __future__ import annotations


def merge_fake_comparison(report: dict, fake: dict) -> None:
    if report.get("router") != "real" or fake.get("router") != "fake":
        raise ValueError("Cần báo cáo real chính và báo cáo fake đối chứng.")
    for key in ("develop_commit", "seconds", "load_processes", "router_mode", "router_timeout_ms",
                "router_catalog_ttl_s", "router_default_model"):
        if report.get(key) != fake.get(key):
            raise ValueError(f"Báo cáo fake khác cấu hình {key}.")
    config = report["configs"][-1]["key"]
    real_delays = {
        row["upstream_ms"] for row in report["cells"] if row["config"] == config and row["concurrency"] == 500
    }
    comparison = [
        row for row in fake["cells"]
        if row["config"] == config and row["concurrency"] == 500 and row["upstream_ms"] in real_delays
    ]
    if not comparison:
        raise ValueError("Chưa có ô real/fake khớp nhau ở cấu hình sau nâng cấp, mức 500.")
    report["fake_comparison"] = {
        "cells": comparison,
        "ceilings": fake.get("generator_ceiling_rps", {}),
        "generated_at": fake.get("generated_at"),
    }


def _router_latency(row: dict) -> str:
    p50, p95 = row.get("router_p50_ms"), row.get("router_p95_ms")
    return f"{p50}/{p95}" if p50 is not None and p95 is not None else "—"


def render_router_section(report: dict) -> list[str]:
    out = [
        "", "## Router IRT có phải nút nghẽn không?", "",
        "| Cấu hình | Provider ms | Đồng thời | Router p50/p95 ms | IRT lỗi / timeout / dùng model mặc định | Redis fallback | CPU router | RAM router |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in report["cells"]:
        resources = row.get("router_container_stats") or {}
        out.append(
            f"| {row['config']} | {row['upstream_ms']} | {row['concurrency']} | {_router_latency(row)} | "
            f"{row.get('router_errors', '—')} / {row.get('router_timeouts', '—')} / {row.get('router_default_fallbacks', '—')} | "
            f"{row.get('redis_fallbacks', '—')} | {resources.get('cpu', '—')} | {resources.get('memory', '—')} |"
        )
    out.extend(["", "Độ trễ IRT tính trên quyết định thành công. CPU và RAM là mẫu Docker lấy trong ô đo."])
    fake = report.get("fake_comparison")
    if not fake:
        out.extend(["", "Chưa có đối chứng fake ở mức 500 để kết luận."])
        return out

    out.extend([
        "", "| Provider ms ở 500 | Real req/s | Fake req/s | Real p95 ms | Fake p95 ms | Nhận định |",
        "| ---: | ---: | ---: | ---: | ---: | --- |",
    ])
    for row in fake["cells"]:
        real = next(item for item in report["cells"] if (
            item["config"], item["upstream_ms"], item["concurrency"]
        ) == (row["config"], row["upstream_ms"], 500))
        comparable = True
        for record, ceilings in ((real, report.get("generator_ceiling_rps", {})), (row, fake["ceilings"])):
            ceiling = ceilings.get(record["config"])
            if (
                (record.get("background_cpu_fraction") or 0) > 0.15
                or (record.get("background_sessions_per_second") or 0) > 1
                or record.get("redis_fallbacks", 0)
                or (ceiling and record["rps"] > 0.7 * ceiling)
            ):
                comparable = False
        if not comparable:
            conclusion = "Đo lại khi máy rảnh hoặc tách máy bắn tải"
        elif real.get("router_errors") or real["rps"] < 0.85 * row["rps"]:
            conclusion = "IRT có dấu hiệu giới hạn tải; thử nhiều bản router sau cân bằng tải"
        else:
            conclusion = "Chưa thấy IRT giới hạn rõ ở ô này"
        out.append(
            f"| {row['upstream_ms']} | {real['rps']:.1f} | {row['rps']:.1f} | "
            f"{real['p95_ms']:.0f} | {row['p95_ms']:.0f} | {conclusion} |"
        )
    return out


def _cell(value: object) -> str:
    if value is None:
        return "—"
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;").replace("\n", " ")


def render_live_section(report: dict) -> list[str]:
    demo = report.get("live_demo")
    if not demo:
        return ["", "## Demo request thật", "", "Chưa chạy demo có phí."]
    out = [
        "", "## Demo request thật", "",
        "| Câu hỏi | Mode | Router chọn | Model trả lời | IRT ms | Model ms | Lượt gọi model | Lỗi lượt đầu | "
        "Token vào/ra | USD | 80 ký tự đầu | Request ID | Kết quả |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | --- | ---: | ---: | --- | --- | --- |",
    ]
    for row in demo["rows"]:
        fields = [row.get("prompt"), row.get("mode") or row.get("strategy")]
        fields.extend(row.get(name) for name in (
            "selected_model", "actual_model", "router_ms", "model_ms", "model_attempts", "first_attempt_error",
        ))
        fields.append(f"{_cell(row.get('prompt_tokens'))}/{_cell(row.get('completion_tokens'))}")
        fields.extend(row.get(name) for name in ("cost_usd", "preview", "request_id", "status"))
        out.append("| " + " | ".join(map(_cell, fields)) + " |")
    out.extend(["", f"Tổng phí đã ghi nhận **${demo['total_usd']}**. Trần **${demo['max_usd']}**. "
                   f"Trạng thái **{_cell(demo.get('status'))}**."])
    return out
