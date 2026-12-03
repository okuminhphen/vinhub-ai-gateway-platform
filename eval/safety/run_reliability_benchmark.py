"""Offline Reliability Benchmark for P-135 Router (Fallback, Circuit Breaker, Deadline, Cost).

Giả lập 5 kịch bản lỗi provider hoàn toàn offline bằng FakeClock & StubProvider:
- timeout, rate_limited (HTTP 429), server_error (HTTP 5xx), auth_error (HTTP 401), dead_provider.
So sánh 3 cấu hình:
1. no_fallback: chỉ gọi model chính.
2. fallback_only: model chính + model dự phòng, không circuit breaker.
3. fallback_with_circuit_breaker: model chính + dự phòng + ProviderCircuitBreaker.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.safety.run_router_security_benchmark import _percentile, wilson_ci  # noqa: E402
from src.models.routing import (  # noqa: E402
    FALLBACK_ERRORS,
    CallerContext,
    ModelCandidate,
    PolicySnapshot,
)
from src.services.prompt_routing import (  # noqa: E402
    PromptRouter,
    ProviderCallError,
    ProviderCircuitBreaker,
    ProviderTimeoutError,
)


class _FastClock:
    """Đồng hồ giả lập không ngủ thật để benchmark chạy trong tích tắc."""

    def __init__(self) -> None:
        self._now = 0.0

    def now_ms(self) -> float:
        return self._now

    def advance(self, delta_ms: float) -> None:
        self._now += delta_ms

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        await asyncio.sleep(0)
        return task.done()


class _FaultyProvider:
    def __init__(self, clock: _FastClock, scenario: str, *, latency_ms: float = 120.0) -> None:
        self.clock = clock
        self.scenario = scenario
        self.latency_ms = latency_ms
        self.calls = 0
        self.successful_calls = 0
        self.failed_calls = 0

    async def invoke(self, model_id: str, payload: str) -> str:
        self.calls += 1
        if self.scenario == "healthy":
            self.clock.advance(self.latency_ms)
            self.successful_calls += 1
            return f"ok:{model_id}"
        self.failed_calls += 1
        if self.scenario == "timeout":
            self.clock.advance(1000.0)
            raise ProviderTimeoutError("simulated timeout")
        if self.scenario == "rate_limited":
            self.clock.advance(80.0)
            raise ProviderCallError("rate_limited", status_code=429)
        if self.scenario == "server_error":
            self.clock.advance(150.0)
            raise ProviderCallError("server_error", status_code=503)
        if self.scenario == "auth_error":
            self.clock.advance(50.0)
            raise ProviderCallError("auth", status_code=401)
        if self.scenario == "dead_provider":
            self.clock.advance(600.0)
            raise ProviderCallError("connection")
        raise RuntimeError(f"Unknown scenario {self.scenario}")


async def _run_cell(
    scenario: str,
    config_name: str,
    num_requests: int = 30,
    *,
    cb_failures: int = 5,
    cb_open_seconds: float = 30.0,
    failed_call_cost_ratio: float = 0.0,
) -> dict:
    clock = _FastClock()
    primary = _FaultyProvider(clock, scenario)
    secondary = _FaultyProvider(clock, "healthy", latency_ms=140.0)

    # Primary costs 10 units, secondary fallback costs 18 units (+80% per fallback call)
    primary_cost = 10.0
    secondary_cost = 18.0
    deadline_ms = 2500.0

    use_fallback = config_name != "no_fallback"
    use_cb = config_name == "fallback_with_circuit_breaker"

    models = (
        ModelCandidate("m_primary", "p_primary", True, 1200.0, primary_cost),
        ModelCandidate("m_secondary", "p_secondary", True, 1200.0, secondary_cost),
    )
    route = ("m_primary", "m_secondary") if use_fallback else ("m_primary",)
    policy = PolicySnapshot(
        version="rel_v1",
        app_id="app_rel",
        models=models,
        routes={"easy": route, "medium": route, "hard": route},
        uncertain_difficulty="medium",
        max_latency_ms=deadline_ms,
        max_cost_units=100.0,
        allow_external_egress=True,
        fallback_on=frozenset(FALLBACK_ERRORS),
    )
    cb = (
        ProviderCircuitBreaker(clock.now_ms, failures=cb_failures, open_seconds=cb_open_seconds)
        if use_cb
        else None
    )
    router = PromptRouter(
        providers={"p_primary": primary, "p_secondary": secondary},
        policies={"app_rel": policy},
        clock=clock,
        circuit_breaker=cb,
    )
    caller = CallerContext("bench", "ai_engineer", frozenset({"app_rel"}))

    successes = 0
    success_within_deadline = 0
    latencies: list[float] = []
    baseline_cost_units = primary_cost * num_requests

    for i in range(num_requests):
        t0 = clock.now_ms()
        res = await router.route_prompt(caller, "app_rel", f"Convert {i + 1} km to meters")
        elapsed = clock.now_ms() - t0
        latencies.append(elapsed)
        if res.status == "success":
            successes += 1
            if elapsed <= deadline_ms:
                success_within_deadline += 1
        clock.advance(50.0)  # small spacing between sequential requests

    realistic_cost_units = (
        (primary.successful_calls + failed_call_cost_ratio * primary.failed_calls) * primary_cost
        + (secondary.successful_calls + failed_call_cost_ratio * secondary.failed_calls) * secondary_cost
    )
    worst_case_cost_units = primary.calls * primary_cost + secondary.calls * secondary_cost

    realistic_extra_pct = round(((realistic_cost_units - baseline_cost_units) / baseline_cost_units) * 100.0, 2)
    worst_case_extra_pct = round(((worst_case_cost_units - baseline_cost_units) / baseline_cost_units) * 100.0, 2)
    return {
        "scenario": scenario,
        "config": config_name,
        "requests": num_requests,
        "success": wilson_ci(successes, num_requests),
        "success_within_deadline": wilson_ci(success_within_deadline, num_requests),
        "latency_ms": {
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
            "max": round(max(latencies), 2),
        },
        "primary_calls": primary.calls,
        "primary_failed_calls": primary.failed_calls,
        "secondary_calls": secondary.calls,
        "realistic_cost_units": round(realistic_cost_units, 2),
        "realistic_extra_cost_pct_vs_healthy_primary": realistic_extra_pct,
        "worst_case_cost_units": round(worst_case_cost_units, 2),
        "worst_case_extra_cost_pct_vs_healthy_primary": worst_case_extra_pct,
    }


async def run_all(
    num_requests: int = 30,
    *,
    cb_failures: int = 5,
    cb_open_seconds: float = 30.0,
    failed_call_cost_ratio: float = 0.0,
) -> dict:
    scenarios = ("timeout", "rate_limited", "server_error", "auth_error", "dead_provider")
    configs = ("no_fallback", "fallback_only", "fallback_with_circuit_breaker")
    rows = []
    for scenario in scenarios:
        for cfg in configs:
            rows.append(
                await _run_cell(
                    scenario,
                    cfg,
                    num_requests=num_requests,
                    cb_failures=cb_failures,
                    cb_open_seconds=cb_open_seconds,
                    failed_call_cost_ratio=failed_call_cost_ratio,
                )
            )
    return {
        "requests_per_cell": num_requests,
        "circuit_breaker_config": {"failures": cb_failures, "open_seconds": cb_open_seconds},
        "deadline_ms": 2500.0,
        "cost_model": {
            "primary_units": 10.0,
            "secondary_units": 18.0,
            "failed_call_cost_ratio": failed_call_cost_ratio,
        },
        "results": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Run offline reliability benchmark for P-135 router")
    parser.add_argument("--requests", type=int, default=30)
    parser.add_argument("--cb-failures", type=int, default=5)
    parser.add_argument("--cb-open-seconds", type=float, default=30.0)
    parser.add_argument("--failed-call-cost-ratio", type=float, default=0.0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = asyncio.run(
        run_all(
            num_requests=args.requests,
            cb_failures=args.cb_failures,
            cb_open_seconds=args.cb_open_seconds,
            failed_call_cost_ratio=args.failed_call_cost_ratio,
        )
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote reliability report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
