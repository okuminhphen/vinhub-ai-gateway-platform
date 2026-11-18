"""Explicit loopback harness for the authenticated F02/F04/F05 application."""

from datetime import UTC, datetime, timedelta

from fastapi import FastAPI

from src.api.deps import get_store
from src.api.evaluations import EvaluationSources
from src.api.observability import ObservabilitySources
from src.config import get_settings
from src.models.f02 import CallerContext, ChatMessage
from src.services.applications import seed_store
from src.services.observability import AlertMonitor, InMemoryTraceStore, VersionedPricing, ingest_trace
from src.services.playground import FakeRoutingPort, get_routing_port
from tests.fixtures.f05.runtime import build_runtime


class TraceDemoPort(FakeRoutingPort):
    """Synthetic completions that publish one metadata-only trace before returning."""

    def __init__(self, store: InMemoryTraceStore, pricing: VersionedPricing, policy_version: str):
        super().__init__()
        self.store, self.pricing, self.policy_version = store, pricing, policy_version

    async def route(self, ctx: CallerContext, messages: list[ChatMessage], temperature: float | None) -> dict:
        response = await super().route(ctx, messages, temperature)
        metadata = response["gateway_metadata"]
        started = datetime.now(UTC)
        fallback = metadata["fallback_used"]
        actual = metadata["actual_model"]
        selected = metadata["selected_model"]
        attempts = []
        if fallback:
            attempts.append({
                "model_id": selected, "attempt_number": 1, "status": "timeout",
                "dispatched_at": started, "latency_ms": 1000, "error_code": "ATTEMPT_TIMEOUT",
            })
        attempts.append({
            "model_id": actual, "attempt_number": len(attempts) + 1, "status": "success",
            "dispatched_at": started + timedelta(seconds=int(fallback)), "latency_ms": 120,
            "usage": response["usage"],
        })
        trace = ingest_trace(self.store, {
            "id": metadata["request_id"], "application_id": ctx.application_id, "created_at": started,
            "status": "success", "attempts": attempts, "fallback_used": fallback,
            "latency_ms": 1120 if fallback else 120, "usage": response["usage"],
            "classification": {
                "task_type": metadata["task_type"], "difficulty": metadata["difficulty"],
                "confidence": metadata["classification_confidence"],
            },
            "routing": {
                "selected_model": selected, "actual_model": actual, "policy_version": self.policy_version,
                "fallback_models": [actual] if fallback else [],
            },
        })
        cost = self.pricing.price_trace(trace).estimated_cost_usd
        metadata.update(
            policy_version=self.policy_version, latency_ms=trace.latency_ms,
            estimated_cost_usd=str(cost) if cost is not None else None,
            routing_reason="Dữ liệu demo tổng hợp",
        )
        return response


def configure_demo(app: FastAPI, *, scenario: str = "pass") -> None:
    if get_settings().app_env == "production":
        raise RuntimeError("The G1 demo requires a non-production environment")

    apps = seed_store()
    runtime = build_runtime(scenario=scenario, app_ids=tuple(apps.apps))
    trace_store = InMemoryTraceStore()
    pricing = VersionedPricing(runtime.runner.prices)
    alerts = AlertMonitor(trace_store, pricing, lambda: datetime.now(UTC))
    port = TraceDemoPort(trace_store, pricing, runtime.runner.candidate.policy_version)
    app.dependency_overrides[get_store] = lambda: apps
    app.dependency_overrides[get_routing_port] = lambda: port
    app.state.observability_sources = ObservabilitySources(trace_store, pricing, frozenset(apps.apps), alerts=alerts)
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)


if __name__ == "__main__":
    from argparse import ArgumentParser

    import uvicorn

    from src.main import app

    parser = ArgumentParser(description="Run the G1 integration demo on loopback")
    parser.add_argument("--scenario", choices=("pass", "fail", "insufficient_data"), default="pass")
    configure_demo(app, scenario=parser.parse_args().scenario)
    uvicorn.run(app, host="127.0.0.1", port=8017)
