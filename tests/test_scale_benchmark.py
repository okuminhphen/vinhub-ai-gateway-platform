"""Benchmark scale ngang (eval/run_scale_benchmark.py, eval/scale_bench_server.py): phần tính toán,
môi trường của backend đo, máy bắn tải với Gateway giả lập và nội dung báo cáo."""

import argparse
import asyncio
import socket

import httpx
import pytest

from eval import run_scale_benchmark as bench
from eval import scale_bench_server as server
from eval.run_scale_benchmark import BenchConfig, BenchmarkError


def cell(config: BenchConfig, upstream_ms: int, concurrency: int, **fields) -> dict:
    data = {
        "config": config.key, "config_label": config.label, "replicas": config.replicas, "pool": config.pool,
        "upstream_ms": upstream_ms, "concurrency": concurrency, "seconds": 20, "wall_seconds": 20.0,
        "requests": 1000, "ok": 1000, "errors": {}, "error_rate": 0.0, "rps": 50.0,
        "p50_ms": 300.0, "p95_ms": 900.0, "p99_ms": 1200.0, "overhead_p50_ms": 100.0, "overhead_p95_ms": 400.0,
        "pg_peak_bench": 12, "pg_peak_total": 14, "pg_new_sessions": 7000, "upstream_calls": 1000,
        "upstream_peak_active": concurrency, "blocked_egress": 0, "server_exited": False,
    } | fields
    return data | {"verdict": bench.verdict(data)}


def report(configs: list[BenchConfig], cells: list[dict], *, levels=(10, 100, 500), upstreams=(0, 2000)) -> dict:
    return {
        "generated_at": "2026-12-08 05:00 UTC",
        "machine": {"platform": "TestOS", "cpu_count": 16, "python": "3.12.2", "pg_version": "17.12",
                    "pg_max_connections": 100, "pg_other_connections": 0, "redis_version": "7.4", "git_commit": "abc1234"},
        "configs": [c.as_dict() for c in configs],
        "concurrency": list(levels), "upstream_ms": list(upstreams), "jev_ms": 0, "seconds": 20,
        "cells": cells, "blocked_egress": 0,
    }


def test_percentile_uses_nearest_rank_and_handles_empty_input():
    values = [float(n) for n in range(1, 101)]
    assert bench.percentile(values, 50) == 50
    assert bench.percentile(values, 95) == 95
    assert bench.percentile(values, 99) == 99
    assert bench.percentile([7.0], 99) == 7
    assert bench.percentile([], 95) == 0


def test_summarize_counts_errors_and_measures_latency_on_successes_only():
    samples = [(100.0, "ok"), (300.0, "ok"), (2500.0, "ok"), (5.0, "503 SERVICE_UNAVAILABLE"), (30000.0, "client_timeout")]
    summary = bench.summarize([bench.Sample(*item) for item in samples], 2.0, simulated_ms=100)
    assert (summary["requests"], summary["ok"]) == (5, 3)
    assert summary["errors"] == {"503 SERVICE_UNAVAILABLE": 1, "client_timeout": 1}
    assert summary["error_rate"] == pytest.approx(0.4)
    assert summary["rps"] == pytest.approx(1.5)
    assert (summary["p50_ms"], summary["p95_ms"]) == (300, 2500)
    assert (summary["overhead_p50_ms"], summary["overhead_p95_ms"]) == (200, 2400)


def test_summarize_without_samples_reports_total_failure():
    summary = bench.summarize([], 1.0, simulated_ms=0)
    assert summary["error_rate"] == 1.0 and summary["rps"] == 0 and summary["p95_ms"] == 0


@pytest.mark.parametrize(("fields", "expected"), [
    ({"ok": 100, "error_rate": 0.0, "overhead_p95_ms": 2000.0}, "ổn"),
    ({"ok": 100, "error_rate": 0.05, "overhead_p95_ms": 100.0}, "ổn"),
    ({"ok": 100, "error_rate": 0.0, "overhead_p95_ms": 2000.1}, "lag"),
    ({"ok": 100, "error_rate": 0.051, "overhead_p95_ms": 100.0}, "sập"),
    ({"ok": 0, "error_rate": 0.0, "overhead_p95_ms": 0.0}, "sập"),
    ({"ok": 100, "error_rate": 0.0, "overhead_p95_ms": 100.0, "server_exited": True}, "sập"),
])
def test_verdict_follows_the_thresholds_fixed_before_measuring(fields, expected):
    assert bench.verdict(fields) == expected


def test_parse_configs_reads_replicas_and_pool_and_rejects_bad_input():
    configs = bench.parse_configs("1x0@develop, 3x10,1x0@develop,3x10@develop")
    assert configs == [BenchConfig(1, 0, legacy=True), BenchConfig(3, 10), BenchConfig(3, 10, legacy=True)]
    assert [c.label for c in configs] == [
        "1 bản, không pool, code hiện tại", "3 bản, pool 10, code đã sửa", "3 bản, pool 10, code hiện tại",
    ]
    assert [c.key for c in configs] == ["1x0@develop", "3x10", "3x10@develop"]
    assert bench.parse_configs(bench.DEFAULT_CONFIGS)[0] == BenchConfig(1, 0, legacy=True)
    for bad in ("", "3", "0x10", "ax1", "3x-1", "3x10@main"):
        with pytest.raises(BenchmarkError):
            bench.parse_configs(bad)


def test_parse_numbers_deduplicates_and_enforces_minimum():
    assert bench.parse_numbers("10,100,10", "--concurrency", minimum=1) == [10, 100]
    assert bench.parse_numbers("0,20", "--upstream-ms", minimum=0) == [0, 20]
    for bad in ("", "0", "ten"):
        with pytest.raises(BenchmarkError):
            bench.parse_numbers(bad, "--concurrency", minimum=1)


def test_slow_upstream_is_measured_only_for_the_first_and_last_config_unless_full():
    configs = [BenchConfig(1, 0, legacy=True), BenchConfig(3, 10, legacy=True), BenchConfig(6, 10)]
    plan = bench.planned_cells(configs, [10, 500], [0, 8000])
    assert [(c.key, u, n) for c, u, n in plan] == [
        ("1x0@develop", 0, 10), ("1x0@develop", 0, 500), ("1x0@develop", 8000, 10), ("1x0@develop", 8000, 500),
        ("3x10@develop", 0, 10), ("3x10@develop", 0, 500),
        ("6x10", 0, 10), ("6x10", 0, 500), ("6x10", 8000, 10), ("6x10", 8000, 500),
    ]
    assert len(bench.planned_cells(configs, [10, 500], [0, 8000], full=True)) == 12


def test_resume_skips_cells_that_already_have_numbers_and_reports_the_interruption(tmp_path, capsys):
    first, last = BenchConfig(1, 0, legacy=True), BenchConfig(3, 10)
    plan = bench.planned_cells([first, last], [10, 500], [0])
    measured = [cell(first, 0, 10), cell(first, 0, 500), cell(last, 0, 10)]
    assert [(c.key, u, n) for c, u, n in bench.remaining_cells(plan, measured)] == [("3x10", 0, 500)]
    assert bench.remaining_cells(plan, []) == plan

    data = report([first, last], measured, levels=(10, 500), upstreams=(0,)) | {"resumed_at": ["2026-12-08 06:40 UTC"]}
    assert "được đo tiếp lúc 2026-12-08 06:40 UTC" in bench.render_markdown(data)
    assert "đo tiếp" not in bench.render_markdown(data | {"resumed_at": []})
    # Thiếu báo cáo cũ thì báo lỗi rõ ràng trước khi đụng tới PostgreSQL.
    assert bench.main(["--resume", "--output-dir", str(tmp_path), "--configs", "1x0"]) == 1
    assert "để đo tiếp" in capsys.readouterr().err


def test_duration_grows_with_slow_upstream():
    assert bench.duration_for(20, 0) == 20
    assert bench.duration_for(20, 2000) == 20
    assert bench.duration_for(20, 8000) == 48


def test_scoped_url_keeps_existing_options_and_tags_connections():
    url = bench.scoped_url("postgresql://u:p%40ss@127.0.0.1:5433/p135_test?sslmode=disable", "scale_bench_ab12")
    query = dict(httpx.URL(url).params)
    assert query == {
        "sslmode": "disable", "options": "-csearch_path=scale_bench_ab12", "application_name": bench.APPLICATION_NAME,
    }
    assert "p%40ss" in url and bench.database_name(url) == "p135_test"


def test_env_file_builds_a_quoted_url_and_requires_a_password(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        '# local\nPOSTGRES_USER=p135\nexport POSTGRES_PASSWORD="p@ss/w:rd"\nPOSTGRES_PORT=5433\nNOT A LINE\n',
        encoding="utf-8",
    )
    values = bench.read_env_file(env_file)
    assert values["POSTGRES_PASSWORD"] == "p@ss/w:rd"
    assert bench.url_from_env_file(values, "p135_test") == "postgresql://p135:p%40ss%2Fw%3Ard@127.0.0.1:5433/p135_test"
    with pytest.raises(BenchmarkError):
        bench.url_from_env_file({"POSTGRES_USER": "p135"}, "p135_test")


def test_resolve_database_url_refuses_a_database_that_is_not_for_tests(monkeypatch):
    args = argparse.Namespace(env_file="", database="p135_test", allow_non_test_db=False)
    monkeypatch.setenv("P135_TEST_POSTGRES_URL", "postgresql://u:p@127.0.0.1:5433/p135")
    with pytest.raises(BenchmarkError, match="test"):
        bench.resolve_database_url(args)
    monkeypatch.setenv("P135_TEST_POSTGRES_URL", "postgresql://u:p@127.0.0.1:5433/p135_test")
    assert bench.resolve_database_url(args).endswith("/p135_test")
    args.allow_non_test_db = True
    monkeypatch.setenv("P135_TEST_POSTGRES_URL", "postgresql://u:p@127.0.0.1:5433/p135")
    assert bench.resolve_database_url(args).endswith("/p135")


def test_server_env_drops_the_callers_secrets_and_dev_config():
    base = {
        "PATH": "/bin", "OPENAI_API_KEY": "sk-real", "TYPESAFE_API_KEY": "ts-real", "LANGFUSE_SECRET_KEY": "lf-real",
        "LANGFUSE_HOST": "https://cloud.langfuse.example", "F01_RESPONSE_CACHE_KEY": "real-cache-key",
        "F01_CLASSIFIER_MODEL": "gpt-5.4-nano", "DATABASE_URL": "postgresql://dev", "REDIS_URL": "redis://dev",
        "P135_GATEWAY_KEY": "gw-real", "AUTH_ADMIN_PASSWORD": "admin-real", "APP_ENV": "production",
    }
    env = bench.server_env(
        base, database_url="postgresql://bench", redis_url="redis://bench/15", pool=10,
        auth_secret="s" * 48,
    )
    assert env["PATH"] == "/bin"
    assert not any(value.endswith("-real") or value == "real-cache-key" for value in env.values())
    assert "LANGFUSE_HOST" not in env and "P135_GATEWAY_KEY" not in env and "AUTH_ADMIN_PASSWORD" not in env
    assert env["LANGFUSE_ENABLED"] == "false" and env["TYPESAFE_API_KEY"] == ""
    assert (env["DATABASE_URL"], env["REDIS_URL"], env["DATABASE_POOL_MAX_SIZE"]) == ("postgresql://bench", "redis://bench/15", "10")
    assert env["F01_EXTERNAL_EGRESS_APP_IDS"] == "" and env["F01_CLASSIFIER_MODEL"] == ""
    assert env["APP_ENV"] == "development" and env["SCALE_BENCH"] == "1"
    assert env["SCALE_BENCH_AS_DEVELOP"] == "0"
    legacy = bench.server_env(
        base, database_url="postgresql://bench", redis_url="redis://bench/15", pool=0,
        auth_secret="s" * 48, legacy=True,
    )
    assert legacy["SCALE_BENCH_AS_DEVELOP"] == "1" and legacy["DATABASE_POOL_MAX_SIZE"] == "0"


def test_describe_failure_prefers_the_gateway_error_code():
    assert bench.describe_failure(503, {"error": {"code": "SERVICE_UNAVAILABLE"}}) == "503 SERVICE_UNAVAILABLE"
    assert bench.describe_failure(429, {"code": "RATE_LIMIT_EXCEEDED"}) == "429 RATE_LIMIT_EXCEEDED"
    assert bench.describe_failure(502, None) == "502"
    assert bench.describe_failure(500, {"error": "boom"}) == "500"


async def test_run_load_keeps_concurrency_and_spreads_requests_round_robin():
    hosts: list[str] = []
    active = peak = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        assert request.headers["authorization"] == "Bearer key-1" and request.url.path == "/v1/chat/completions"
        hosts.append(request.url.host)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, json={"model": "m"})

    samples, wall = await bench.run_load(
        ["http://a.test", "http://b.test", "http://c.test"], "key-1", concurrency=6, seconds=0.2,
        transport=httpx.MockTransport(handler),
    )
    assert peak == 6 and wall >= 0.2
    assert len(samples) == len(hosts) and all(sample.outcome == "ok" for sample in samples)
    counts = [hosts.count(host) for host in ("a.test", "b.test", "c.test")]
    assert max(counts) - min(counts) <= 1


async def test_run_load_ramps_up_and_counts_only_requests_sent_after_the_ramp():
    seen: list[tuple[float, int]] = []  # (giây kể từ lúc bắt đầu, số request đang chạy)
    paths: list[tuple[str, str]] = []
    active = 0
    loop = asyncio.get_running_loop()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active
        active += 1
        seen.append((loop.time() - began, active))
        paths.append((request.url.host, request.url.path))
        await asyncio.sleep(0.02)
        active -= 1
        return httpx.Response(200, json={"ok": True})

    began = loop.time()
    samples, wall = await bench.run_load(
        ["http://a.test", "http://b.test"], "key-1", concurrency=4, seconds=0.3, ramp=0.4, offset=1,
        path=bench.ECHO_PATH, transport=httpx.MockTransport(handler),
    )
    # Bốn luồng vào cuộc cách nhau 0,1 giây thay vì cùng lúc.
    assert max(count for at, count in seen if at < 0.08) == 1
    assert min(at for at, count in seen if count == 4) >= 0.25
    # Request gửi trong lúc khởi động dần không được tính, và thời lượng chỉ tính từ sau đó.
    assert 0 < len(samples) < len(seen) and 0.3 <= wall < 0.6
    assert len(samples) <= sum(1 for at, _ in seen if at >= 0.35)
    assert paths[0] == ("b.test", bench.ECHO_PATH)  # `offset` chọn bản nhận request đầu tiên


def test_load_is_split_across_processes_with_a_ramp_sized_to_the_provider():
    assert bench.load_shares(10, 8) == [10]
    assert bench.load_shares(100, 8) == [50, 50]
    assert bench.load_shares(500, 8) == [63, 63, 63, 63, 62, 62, 62, 62]
    assert bench.load_shares(500, 1) == [500]
    assert sum(bench.load_shares(501, 3)) == 501
    assert [bench.ramp_for(ms) for ms in (0, 20, 2000, 8000, 60000)] == [1.0, 1.0, 2.0, 8.0, 10.0]


def test_cpu_noise_is_the_busy_share_of_the_whole_machine():
    assert bench.busy_fraction((10.0, 100.0), (15.0, 120.0)) == 0.25
    assert bench.busy_fraction(None, (15.0, 120.0)) is None
    assert bench.busy_fraction((10.0, 100.0), (10.0, 100.0)) is None  # đồng hồ chưa nhích
    before = bench.cpu_times()
    if before is not None:  # hệ điều hành có số đo: tổng thời gian không giảm, phần bận không vượt tổng
        after = bench.cpu_times()
        assert after[1] >= before[1] and 0 <= before[0] <= before[1]


async def test_run_load_records_gateway_errors_and_client_failures():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls % 3 == 1:
            return httpx.Response(503, json={"error": {"code": "SERVICE_UNAVAILABLE"}})
        if calls % 3 == 2:
            raise httpx.ReadTimeout("slow", request=request)
        raise httpx.ConnectError("down", request=request)

    samples, _ = await bench.run_load(
        ["http://a.test"], "key-1", concurrency=1, seconds=0.05, transport=httpx.MockTransport(handler),
    )
    outcomes = {sample.outcome for sample in samples}
    assert outcomes == {"503 SERVICE_UNAVAILABLE", "client_timeout", "connect_error"}
    assert bench.summarize(samples, 1.0, simulated_ms=0)["error_rate"] == 1.0


def test_report_compares_current_and_upgraded_system_from_measured_cells():
    current, pooled, upgraded = BenchConfig(1, 0, legacy=True), BenchConfig(1, 10, legacy=True), BenchConfig(3, 10)
    cells = [
        cell(current, 2000, 10, rps=4.8, p95_ms=2300.0, overhead_p95_ms=300.0),
        cell(current, 2000, 500, rps=20.0, p95_ms=26000.0, overhead_p95_ms=24000.0, pg_peak_total=61),
        cell(current, 0, 500, rps=21.0, pg_new_sessions=7000, pg_peak_bench=40),
        cell(pooled, 0, 500, rps=60.0, pg_new_sessions=0, pg_peak_bench=10),
        cell(upgraded, 2000, 10, rps=4.9, p95_ms=2100.0, overhead_p95_ms=100.0),
        cell(upgraded, 2000, 500, rps=180.0, p95_ms=2900.0, overhead_p95_ms=900.0, pg_peak_bench=30),
        cell(BenchConfig(3, 0, legacy=True), 0, 500, requests=1000, ok=400, error_rate=0.6,
             errors={"503 SERVICE_UNAVAILABLE": 600}),
    ]
    data = report([current, pooled, BenchConfig(3, 0, legacy=True), upgraded], cells)
    lines = bench.findings(data)
    text = bench.render_markdown(data)

    assert any(
        line.startswith("Hệ thống hiện tại (1 bản, không pool, code hiện tại), provider 2.000 ms") and "**lag**" in line
        for line in lines
    )
    assert any("thông lượng đổi từ 20,0 lên 180,0 req/giây (×9,00)" in line for line in lines)
    assert any("7,00 kết nối PostgreSQL mới khi không có pool và 0,00 khi có pool" in line for line in lines)
    assert any("Có 1 lượt đo rơi vào trạng thái sập" in line and "503 SERVICE_UNAVAILABLE × 600" in line for line in lines)
    assert any("61 trên trần 100" in line for line in lines)
    assert "## Trước và sau: 1 bản, không pool, code hiện tại so với 3 bản, pool 10, code đã sửa" in text
    assert "| Cực nhiều | 500 | 20,0 | 26.000 | 0% | **lag** | 180,0 | 2.900 | 0% | **ổn** |" in text
    # Ô chưa đo hiện gạch ngang thay vì số bịa.
    assert "| Nhiều | 100 | — | — | — | — | — | — | — | — |" in text
    assert "## Hướng mở rộng tiếp theo" in text and "PgBouncer" in text
    assert "60,0% (503 SERVICE_UNAVAILABLE × 600)" in text


def test_report_with_a_single_config_or_no_cells_still_renders():
    only = BenchConfig(1, 0)
    text = bench.render_markdown(report([only], [cell(only, 0, 10)], levels=(10,), upstreams=(0,)))
    assert "## Trước và sau" not in text and "| 1 bản, không pool, code đã sửa | 10 |" in text
    empty = report([only, BenchConfig(3, 10)], [])
    assert bench.findings(empty) == []
    assert "Chưa có lượt đo nào hoàn tất." in bench.render_markdown(empty)


def test_report_flags_configs_measured_while_other_processes_used_postgres():
    current, upgraded = BenchConfig(1, 0, legacy=True), BenchConfig(3, 10)
    data = report([current, upgraded], [cell(current, 0, 10), cell(upgraded, 0, 10)], levels=(10,), upstreams=(0,))
    data["background_sessions_per_second"] = {current.key: 0.0, upgraded.key: 0.33}
    quiet = bench.render_markdown(data)
    assert "Số đo bị nhiễu" not in quiet and "cao nhất | 0,3 |" in quiet
    data["background_sessions_per_second"][current.key] = 46.5
    noisy = bench.render_markdown(data)
    assert "**Số đo bị nhiễu.**" in noisy and "các cấu hình: 1 bản, không pool, code hiện tại." in noisy
    assert "cao nhất | 46,5 |" in noisy


def test_report_marks_cells_near_the_generator_ceiling_and_shows_server_side_latency():
    current, upgraded = BenchConfig(1, 0, legacy=True), BenchConfig(6, 10)
    cells = [
        cell(current, 0, 500, rps=19.0, server_p95_ms=350.0),
        cell(upgraded, 0, 500, rps=300.0, server_p95_ms=1234.0),
        cell(upgraded, 0, 10, rps=40.0),  # lượt đo cũ chưa có số phía server
    ]
    data = report([current, upgraded], cells, levels=(10, 500), upstreams=(0,))
    data |= {"generator_ceiling_rps": {current.key: 900.0, upgraded.key: 400.0}, "load_processes": 8}
    text = bench.render_markdown(data)

    assert "1 bản, không pool, code hiện tại: 900 req/giây; 6 bản, pool 10, code đã sửa: 400 req/giây" in text
    assert "| 6 bản, pool 10, code đã sửa | 500 | 300,0 † |" in text and "| 500 | 19,0 |" in text
    assert "| 1.234 |" in text and "| 400 | — |" in text
    assert any("Có 1 lượt vượt 70% trần đó" in line for line in bench.findings(data))
    data["generator_ceiling_rps"][upgraded.key] = 1500.0
    assert any("Không lượt nào vượt 70% trần đó" in line for line in bench.findings(data))
    assert "†" not in bench.render_markdown(data).split("## Giới hạn của phép đo")[0]


def test_sessions_per_request_counts_requests_the_backend_handled_including_the_ramp():
    only = BenchConfig(1, 0)
    assert bench.sessions_per_request(cell(only, 0, 10, pg_new_sessions=7700, requests=1000, upstream_calls=1100)) == 7.0
    assert bench.sessions_per_request(cell(only, 0, 10, pg_new_sessions=7000, requests=1000, upstream_calls=0)) == 7.0


def test_report_flags_a_machine_that_was_busy_with_other_programs():
    current, upgraded = BenchConfig(1, 0, legacy=True), BenchConfig(3, 10)
    data = report([current, upgraded], [cell(current, 0, 10), cell(upgraded, 0, 10)], levels=(10,), upstreams=(0,))
    assert "không đo được" in bench.render_markdown(data)
    data["background_cpu_fraction"] = {current.key: 0.04, upgraded.key: 0.12}
    quiet = bench.render_markdown(data)
    assert "Máy không rảnh" not in quiet and "cao nhất | 12,0% |" in quiet
    data["background_cpu_fraction"][upgraded.key] = 0.52
    busy = bench.render_markdown(data)
    warning = next(line for line in busy.splitlines() if "**Máy không rảnh lúc đo.**" in line)
    assert upgraded.label in warning
    assert current.label not in warning


def test_report_flags_every_cell_with_more_than_five_percent_default_irt_fallbacks():
    config = BenchConfig(6, 10)
    levels = (10, 100, 200, 500)
    cells = [
        cell(config, 2000, concurrency, requests=100, ok=100, router_default_fallbacks=defaults)
        for concurrency, defaults in zip(levels, (4, 5, 6, 100), strict=True)
    ]
    markdown = bench.render_markdown(report([config], cells, levels=levels, upstreams=(2000,)))
    warnings = [line for line in markdown.splitlines() if "IRT đã bị bỏ qua" in line]
    assert len(warnings) == 2
    assert all(config.label in line and "2.000 ms" in line for line in warnings)
    assert "200 đồng thời" in warnings[0] and "6/100" in warnings[0] and "6,0%" in warnings[0]
    assert "500 đồng thời" in warnings[1] and "100/100" in warnings[1] and "100,0%" in warnings[1]


def test_render_only_rebuilds_the_report_from_saved_numbers(tmp_path, capsys):
    only = BenchConfig(1, 0)
    data = report([only], [cell(only, 0, 10)], levels=(10,), upstreams=(0,))
    assert bench.main(["--render-only", "--output-dir", str(tmp_path)]) == 1
    assert "report.json" in capsys.readouterr().err
    bench.write_report(data, tmp_path)
    (tmp_path / "REPORT.md").unlink()
    assert bench.main(["--render-only", "--output-dir", str(tmp_path)]) == 0
    assert "| 1 bản, không pool, code đã sửa | 10 |" in (tmp_path / "REPORT.md").read_text(encoding="utf-8")


def test_number_formatting_uses_vietnamese_separators():
    assert bench.fmt_int(7672.4) == "7.672"
    assert bench.fmt_dec(1234.56) == "1.234,6"
    assert bench.fmt_dec(0.5, 2) == "0,50"
    assert bench.fmt_pct(0.051) == "5,1%"


# --- Bản backend đo -----------------------------------------------------------------


async def test_mock_provider_sleeps_tracks_in_flight_calls_and_returns_a_completion():
    state = server.UpstreamState(delay_ms=20)
    complete = server.make_completion(state)
    results = await asyncio.gather(*(complete(model="openai/gpt-5-nano", api_key="synthetic") for _ in range(5)))
    assert state.snapshot()["delay_ms"] == 20
    assert (state.calls, state.peak_active, state.active) == (5, 5, 0)
    assert results[0].choices[0].finish_reason == "stop" and results[0].choices[0].message.content == server.ANSWER
    assert (results[0].usage.prompt_tokens, results[0].usage.completion_tokens) == (40, 20)
    state.reset()
    assert (state.calls, state.peak_active) == (0, 0)


def test_mock_irt_uses_only_allowed_candidates():
    request = httpx.Request("POST", "http://localhost/route", json={
        "candidates": ["gpt-5.6-luna", "qwen-flash"], "mode": "can_bang",
    })
    data = server.fake_irt_response(request).json()
    assert data["model"] == "qwen-flash"
    assert data["fallback_chain"] == ["qwen-flash", "gpt-5.6-luna"]
    assert data["mode"] == "can_bang"
    assert server.fake_irt_response(httpx.Request("POST", "http://localhost/route", json={
        "candidates": ["unknown"],
    })).status_code == 422


def test_egress_guard_blocks_external_hosts_and_counts_them(monkeypatch):
    resolved = []
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs: resolved.append(host) or [])
    state = server.UpstreamState()
    monkeypatch.setattr(socket.socket, "connect", socket.socket.connect)
    monkeypatch.setattr(socket.socket, "connect_ex", socket.socket.connect_ex)
    server.install_egress_guard(state)
    for host in ("127.0.0.1", "localhost", b"LOCALHOST.", None):
        socket.getaddrinfo(host, 80)
    for host in ("api.openai.com", "api.typesafe.ai", "169.254.169.254"):
        with pytest.raises(server.EgressBlockedError):
            socket.getaddrinfo(host, 443)
    assert len(resolved) == 4 and state.blocked_egress == 3
    with socket.socket() as sock, pytest.raises(server.EgressBlockedError):
        sock.connect(("192.0.2.1", 80))
    assert state.snapshot()["blocked_egress"] == 4


async def test_current_code_mode_restores_the_develop_read_path(monkeypatch):
    import threading

    import src.api.gateway as gateway_api
    import src.services.active_gateway as active_gateway
    import src.services.smart_routing.irt_router as router
    from src import db
    from src.services.smart_routing.model_registry import DynamicModelRegistry

    opened = []
    monkeypatch.setattr(db, "_pools", {})
    monkeypatch.setattr(db, "connect", lambda url, **options: opened.append(url))
    # Trả lại bản gốc sau test.
    monkeypatch.setattr(router, "to_thread", router.to_thread)
    monkeypatch.setattr(gateway_api, "shared_connection", gateway_api.shared_connection)
    monkeypatch.setattr(active_gateway, "shared_connection", active_gateway.shared_connection)
    monkeypatch.setattr(DynamicModelRegistry, "for_postgres", DynamicModelRegistry.for_postgres)
    url = "postgresql://p135:fixture@127.0.0.1:15432/p135"

    server.run_as_develop()

    assert await router.to_thread(threading.get_ident) == threading.get_ident()
    assert await router.to_thread(lambda a, *, b: a + b, 1, b=2) == 3
    for module in (gateway_api, active_gateway):
        with module.shared_connection(url):  # mỗi lượt đọc lại mượn kết nối riêng
            db.open_postgres(url)
            db.open_postgres(url)
    assert len(opened) == 4
    registry = DynamicModelRegistry.for_postgres(url)
    assert registry._store_factory.__closure__ is not None  # nạp qua policy_transaction như develop
    assert "policy_transaction" in registry._store_factory.__code__.co_freevars


def test_bench_server_refuses_to_start_outside_the_benchmark(monkeypatch, capsys):
    monkeypatch.delenv("SCALE_BENCH", raising=False)
    monkeypatch.setattr("sys.argv", ["scale_bench_server.py", "--port", "1"])
    assert server.main() == 2
    assert "SCALE_BENCH=1" in capsys.readouterr().err


def test_default_real_matrix_keeps_all_sixty_cells():
    configs = bench.parse_configs(bench.DEFAULT_CONFIGS)
    cells = bench.planned_cells(configs, [10, 100, 500], [0, 20, 2000, 8000])
    assert len(cells) == 60


def test_combines_matching_500_fake_control_without_changing_real_cells():
    from eval.scale_bench_report import merge_fake_comparison, render_router_section

    config = BenchConfig(6, 10)
    real_row = cell(config, 2000, 500, rps=20, p95_ms=4500, router_errors=7,
                    router_p50_ms=70, router_p95_ms=1900, router_default_fallbacks=7)
    fake_row = cell(config, 2000, 500, rps=40, p95_ms=2800)
    real = report([config], [real_row]) | {"router": "real", "seconds": 20}
    fake = report([config], [fake_row]) | {"router": "fake", "seconds": 20}
    merge_fake_comparison(real, fake)
    assert real["cells"] == [real_row]
    assert "IRT có dấu hiệu giới hạn" in "\n".join(render_router_section(real))
    with pytest.raises(ValueError, match="seconds"):
        merge_fake_comparison(real, fake | {"seconds": 30})


def test_postgres_loopback_check_rejects_hostaddr_and_service_overrides(monkeypatch):
    monkeypatch.delenv("PGHOSTADDR", raising=False)
    monkeypatch.delenv("PGSERVICE", raising=False)
    assert bench.loopback_url("postgresql://localhost/p135_test")
    assert not bench.loopback_url("postgresql://localhost/p135_test?hostaddr=192.0.2.1")
    assert not bench.loopback_url("postgresql://localhost/p135_test?service=test")
    assert not bench.loopback_url("http://example.test:8090")


def test_wait_for_router_counts_until_completions_settle(monkeypatch):
    durations = []
    counts = iter([12, 13, 14, 14, 14, 14, 14])
    timer = [0.0]

    def reply(request):
        assert request.url.path == "/health"
        return httpx.Response(200, json={"n_requests": next(counts)})

    client = httpx.Client(transport=httpx.MockTransport(reply))

    def sleep(seconds):
        durations.append(seconds)
        timer[0] += seconds

    monkeypatch.setattr(bench.httpx, "Client", lambda **_: client)
    monkeypatch.setattr(bench.time, "monotonic", lambda: timer[0])
    monkeypatch.setattr(bench.time, "sleep", sleep)
    assert bench.wait_for_router_idle("http://127.0.0.1:8090") == 3
    assert durations == [0.5] * 6
