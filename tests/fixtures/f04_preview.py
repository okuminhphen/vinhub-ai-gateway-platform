"""Run the main FastAPI app with synthetic F04 data on loopback for UI review."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import uvicorn
from fastapi import Header

from src.api.observability import ObservabilitySources, get_caller
from src.main import app
from src.models.observability import AlertThresholdConfig, ModelPrice, QualityScore
from src.services.observability import AlertMonitor, InMemoryTraceStore, VersionedPricing, ingest_trace
from src.services.observability_access import CallerContext


def main() -> None:
    samples = json.loads(Path(__file__).with_name("f04_traces.json").read_text(encoding="utf-8"))
    store = InMemoryTraceStore()
    for trace in samples["traces"]:
        ingest_trace(store, trace)
    pricing = VersionedPricing(ModelPrice.model_validate(row) for row in samples["prices"])
    preview_time = datetime(2026, 11, 16, 7, tzinfo=UTC)
    alerts = AlertMonitor(store, pricing, lambda: preview_time)
    alerts.create(
        AlertThresholdConfig(
            metric="total_cost_usd",
            threshold=Decimal("0.005"),
            application_id="app_001",
        )
    )
    alerts.create(AlertThresholdConfig(metric="p95_latency_ms", threshold=Decimal("9000")))
    preview_time = datetime(2026, 11, 16, 9, tzinfo=UTC)
    alerts.evaluate()
    app.state.observability_sources = ObservabilitySources(
        store=store,
        pricing=pricing,
        application_exists=frozenset(samples["applications"]).__contains__,
        quality=tuple(QualityScore.model_validate(row) for row in samples["quality"]),
        alerts=alerts,
    )

    def preview_caller(authorization: Annotated[str | None, Header()] = None) -> CallerContext | None:
        scheme, _, identity = (authorization or "").partition(" ")
        caller = samples["callers"].get(identity) if scheme.lower() == "bearer" else None
        return CallerContext.model_validate(caller) if caller is not None else None

    app.dependency_overrides[get_caller] = preview_caller
    uvicorn.run(app, host="127.0.0.1", port=8014)


if __name__ == "__main__":
    main()
