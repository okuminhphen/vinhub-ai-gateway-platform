"""Run 10–20 paid text requests through a deployed Gateway and append the F04 evidence."""

from __future__ import annotations

import argparse
import json
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row

from eval.run_scale_benchmark import DEFAULT_OUTPUT_DIR, loopback_url, write_report
from eval.scale_bench_prompts import PROMPTS
from src.db import is_postgres
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_store import read_active_snapshot

ONE_MILLION = Decimal(1_000_000)


class DemoError(ValueError):
    pass


def money(value: object) -> Decimal:
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        raise DemoError("Số tiền không hợp lệ.") from None
    if not amount.is_finite() or amount < 0:
        raise DemoError("Số tiền phải hữu hạn và không âm.")
    return amount


def worst_case(prompt: str, max_tokens: int, prices: list[tuple[Decimal, Decimal]]) -> Decimal:
    """Reserve one attempt for every priced candidate. Bytes conservatively bound input tokens."""
    if not prices:
        raise DemoError("Catalog không có giá khả dụng.")
    # Allow headroom for chat framing and mask placeholders in addition to raw text.
    input_bound = len(prompt.encode("utf-8")) * 2 + 256
    return sum((inp * input_bound + out * max_tokens for inp, out in prices), Decimal(0)) / ONE_MILLION


def read_prices(conn) -> list[tuple[Decimal, Decimal]]:
    rows = conn.execute("""
        SELECT m.id, prices.price_in, prices.price_out, current_price.complete
        FROM models m JOIN providers p ON p.id = m.provider_id
        LEFT JOIN LATERAL (
            SELECT max(price_in) price_in, max(price_out) price_out
            FROM model_prices WHERE model_id = m.id
        ) prices ON true
        LEFT JOIN LATERAL (
            SELECT price_in IS NOT NULL AND price_out IS NOT NULL AS complete
            FROM model_prices
            WHERE model_id = m.id AND effective_from <= statement_timestamp()
            ORDER BY effective_from DESC, id DESC LIMIT 1
        ) current_price ON true
        WHERE m.enabled AND p.status = 'active' AND coalesce(m.capabilities->>'chat', 'true') <> 'false'
    """).fetchall()
    if any(not row["complete"] for row in rows):
        raise DemoError("Có model chat khả dụng thiếu giá hiệu lực. Hãy kiểm tra catalog trước khi gửi.")
    return [(money(row["price_in"]), money(row["price_out"])) for row in rows]


def read_trace(conn, app_id: str, request_id: str) -> dict | None:
    return conn.execute("""
        SELECT r.routing_decision, r.selected_model_id, r.actual_model_id, r.cost_usd,
               r.prompt_tokens, r.completion_tokens,
               attempts.model_ms, attempts.model_attempts, attempts.first_attempt_error,
               (coalesce(attempts.unknown_cost, false)
                OR EXISTS (SELECT 1 FROM request_auxiliary_calls a
                           WHERE a.request_id = r.id AND a.cost_usd IS NULL)) AS unknown_cost
        FROM requests r
        CROSS JOIN LATERAL (
            SELECT sum(a.latency_ms) AS model_ms, count(*) AS model_attempts,
                   (array_agg(CASE WHEN a.status <> 'success' THEN a.error_code END
                              ORDER BY a.attempt_number))[1] AS first_attempt_error,
                   bool_or(a.cost_usd IS NULL) AS unknown_cost
            FROM request_attempts a WHERE a.request_id = r.id
        ) attempts
        WHERE r.id = %s AND r.application_id = %s
    """, (request_id, app_id)).fetchone()


def record_response(response: httpx.Response, trace: dict | None) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = {}
    meta = body.get("gateway_metadata") or {}
    usage = body.get("usage") or {}
    choice = next(iter(body.get("choices") or ()), {})
    answer = (choice.get("message") or {}).get("content")
    row = {
        "status": f"HTTP {response.status_code}",
        "request_id": response.headers.get("x-request-id") or meta.get("request_id"),
        "selected_model": meta.get("selected_model"), "actual_model": meta.get("actual_model"),
        "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
        "preview": answer[:80] if isinstance(answer, str) else None,
    }
    if not trace:
        return row
    routing = trace["routing_decision"] or {}
    strategy, _, selection = routing.get("strategy", "").partition(":")
    mode = (selection.partition(":")[0] or None) if strategy.startswith("irt_router") else None
    cost = None if trace["unknown_cost"] else trace["cost_usd"]
    if cost is None and not trace["unknown_cost"] and response.is_success:
        cost = meta.get("estimated_cost_usd")
    model_attempts = trace["model_attempts"]
    row.update(
        mode=mode, router_ms=routing.get("routing_latency_ms") if mode != "router_unavailable" else None,
        model_ms=trace["model_ms"], model_attempts=model_attempts, selected_model=trace["selected_model_id"],
        first_attempt_error=trace["first_attempt_error"] if model_attempts > 1 else None,
        actual_model=trace["actual_model_id"], cost_usd=str(money(cost)) if cost is not None else None,
        prompt_tokens=trace["prompt_tokens"], completion_tokens=trace["completion_tokens"],
    )
    return row


def run_demo(client: httpx.Client, conn, app_id: str, report: dict, output: Path, *,
             count: int, max_tokens: int, cap: Decimal) -> int:
    demo = report["live_demo"] = {"max_usd": str(cap), "total_usd": "0", "rows": [], "status": "in_progress"}
    spent = Decimal(0)
    for prompt in PROMPTS[:count]:
        estimate = worst_case(prompt, max_tokens, read_prices(conn))
        if spent + estimate > cap:
            demo["status"] = "budget_limit"
            break
        row = {"prompt": prompt, "reserved_usd": str(estimate), "status": "in_flight"}
        demo["rows"].append(row)
        write_report(report, output)
        try:
            response = client.post("/v1/chat/completions", json={
                "model": "auto", "messages": [{"role": "user", "content": prompt}],
                "max_completion_tokens": max_tokens,
            })
        except httpx.HTTPError as error:
            row["status"] = type(error).__name__
            demo["status"] = "unknown_cost"
            break

        req_id = response.headers.get("x-request-id")
        trace = read_trace(conn, app_id, req_id) if req_id else None
        row.update(record_response(response, trace))
        if row.get("cost_usd") is None:
            demo["status"] = "unknown_cost"
            break
        spent += money(row["cost_usd"])
        demo["total_usd"] = str(spent)
        write_report(report, output)
        if spent > cap:
            demo["status"] = "budget_exceeded"
            break
    else:
        demo["status"] = "complete"
    write_report(report, output)
    print(f"Demo {demo['status']}. Tổng đã ghi nhận: ${spent}. Báo cáo: {output / 'REPORT.md'}")
    return 0 if demo["status"] == "complete" else 1


def verify_demo_application(dsn: str, key: str) -> str:
    """Use local catalog state to reject the wrong app or policy before paying for a request."""
    if not is_postgres(dsn):
        raise DemoError("Demo cần PostgreSQL của Gateway để kiểm tra app, policy và chi phí.")
    store = PostgresApplicationStore(dsn)
    caller = store.resolve_key(key)
    app = store.get_app(caller.application_id) if caller else None
    if not app or app.status != "active" or not app.allow_external_egress:
        raise DemoError("Key phải thuộc app active có allow_external_egress=true trong DB của Gateway.")
    policy = read_active_snapshot(dsn, app.id)
    if policy is None or policy.snapshot.smart_routing is None:
        raise DemoError("App cần một Routing Policy IRT đang áp dụng trước khi chạy demo.")
    return app.id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-spend", action="store_true")
    parser.add_argument("--max-usd", default="0.30")
    parser.add_argument("--count", type=int, choices=range(10, 21), default=12)
    parser.add_argument("--max-completion-tokens", type=int, choices=range(1, 513), default=512, metavar="1..512")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args(argv)
    if not args.confirm_spend:
        parser.error("Demo có phí. Chỉ gửi khi người chạy đặt --confirm-spend.")
    parsed = urlsplit(args.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or (
        parsed.scheme == "http" and not loopback_url(args.base_url)
    ) or parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        parser.error("--base-url phải là origin HTTPS hoặc HTTP loopback, không có credential.")
    values = dotenv_values(args.env_file) if args.env_file.is_file() else {}

    def setting(name):
        return (os.environ.get(name) or values.get(name) or "").strip()

    key = setting("P135_GATEWAY_KEY")
    dsn = setting("P135_DEMO_DATABASE_URL") or setting("DATABASE_URL")
    if not key or not dsn:
        parser.error("Cần P135_GATEWAY_KEY và DATABASE_URL (hoặc P135_DEMO_DATABASE_URL) của Gateway đang đo.")
    source = args.output_dir / "report.json"
    lock = args.output_dir / ".live-demo.lock"
    try:
        cap = money(args.max_usd)
        if cap <= 0:
            raise DemoError("--max-usd phải lớn hơn 0.")
        if not source.is_file():
            raise DemoError("Cần report.json của benchmark trước khi nối demo.")
        with lock.open("x", encoding="utf-8"):
            pass
    except (DemoError, OSError) as error:
        print(f"Lỗi: {error}", file=sys.stderr)
        return 2
    try:
        report = json.loads(source.read_text(encoding="utf-8"))
        if report.get("live_demo"):
            raise DemoError("Báo cáo đã có demo. Dùng thư mục báo cáo mới nếu cần chạy lại có phí.")
        app_id = verify_demo_application(dsn, key)
        with (
            psycopg.connect(dsn, row_factory=dict_row, autocommit=True, connect_timeout=5) as conn,
            httpx.Client(
                base_url=args.base_url, timeout=90, trust_env=False, follow_redirects=False,
                headers={"Authorization": f"Bearer {key}", "X-Gateway-Cache": "bypass"},
            ) as client,
        ):
            return run_demo(client, conn, app_id, report, args.output_dir, count=args.count,
                            max_tokens=args.max_completion_tokens, cap=cap)
    except DemoError as error:
        print(f"Lỗi: {error}", file=sys.stderr)
    except (OSError, psycopg.Error, ValueError) as error:
        print(f"Demo dừng ({type(error).__name__}). Kiểm tra DB và kết quả lưu trong report.json.", file=sys.stderr)
    finally:
        lock.unlink(missing_ok=True)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
