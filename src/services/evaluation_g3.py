"""Platform Admin projection of the B3 aggregate artifact."""

from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt, model_validator

G3Strategy = Literal["fixed_cheap", "fixed_strong", "rules_only", "router_current", "router_v2"]
STRATEGIES: tuple[G3Strategy, ...] = get_args(G3Strategy)
_MAX_REPORT_BYTES = 8 * 1024 * 1024
_Usd = Annotated[Decimal, Field(ge=0, allow_inf_nan=False)]
_Rate = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class _Metrics(BaseModel):
    completed_cases: NonNegativeInt = 0
    total_cost_cases: NonNegativeInt = 0
    total_cost_usd: _Usd | None = None
    latency_cases: NonNegativeInt = 0
    p50_ms: NonNegativeInt | None = None
    p95_ms: NonNegativeInt | None = None
    fallback_rate: _Rate | None = None


class _MeasuredRow(_Metrics):
    correct: NonNegativeInt


class _Acceptance(BaseModel):
    passed: bool
    quality_pass: bool | None
    cost_pass: bool | None


class _Artifact(BaseModel):
    cases: PositiveInt
    strategies: dict[G3Strategy, _MeasuredRow]
    acceptance: _Acceptance

    @model_validator(mode="after")
    def verify_coverage(self):
        if set(self.strategies) != set(STRATEGIES):
            raise ValueError("Expected all five B3 strategies")
        for row in self.strategies.values():
            if not max(row.correct, row.total_cost_cases, row.latency_cases) <= row.completed_cases <= self.cases:
                raise ValueError("Invalid B3 coverage")
            if (row.total_cost_usd is None) != (row.total_cost_cases == 0):
                raise ValueError("Invalid B3 billing coverage")
        return self


class G3MetricsRow(_Metrics):
    strategy: G3Strategy
    correct: NonNegativeInt | None = None
    quality_retention: float | None = None
    savings: float | None = None


class G3MetricsReport(BaseModel):
    status: Literal["pending", "partial", "completed"] = "pending"
    expected_cases: PositiveInt = 60
    rows: list[G3MetricsRow]
    verdict: Literal["pass", "fail", "insufficient_data"] = "insufficient_data"
    quality_pass: bool | None = None
    cost_pass: bool | None = None
    quality_threshold: float = 0.95
    savings_threshold: float = 0.40


def _metrics(strategy: G3Strategy, artifact: _Artifact, strong: _MeasuredRow) -> G3MetricsRow:
    row = artifact.strategies[strategy]
    full_quality = strong.completed_cases == row.completed_cases == artifact.cases and strong.correct > 0
    full_cost = strong.total_cost_cases == row.total_cost_cases == artifact.cases
    savings = None
    if full_cost and strong.total_cost_usd and row.total_cost_usd is not None:
        savings = float(1 - row.total_cost_usd / strong.total_cost_usd)
    return G3MetricsRow(
        **row.model_dump(exclude={"correct"}), strategy=strategy,
        correct=row.correct if row.completed_cases else None,
        quality_retention=row.correct / strong.correct if full_quality else None,
        savings=savings,
    )


def read_g3_metrics(path: Path) -> G3MetricsReport:
    try:
        with path.open("rb") as file:
            payload = file.read(_MAX_REPORT_BYTES + 1)
    except FileNotFoundError:
        return G3MetricsReport(rows=[G3MetricsRow(strategy=strategy) for strategy in STRATEGIES])
    if len(payload) > _MAX_REPORT_BYTES:
        raise ValueError("B3 report exceeds read limit")
    artifact = _Artifact.model_validate_json(payload)
    strong = artifact.strategies["fixed_strong"]
    rows = [_metrics(strategy, artifact, strong) for strategy in STRATEGIES]
    completed = all(row.completed_cases == artifact.cases for row in rows)
    started = any(row.completed_cases for row in rows)
    targets = artifact.acceptance
    verdict: Literal["pass", "fail", "insufficient_data"] = "insufficient_data"
    if completed and targets.quality_pass is not None and targets.cost_pass is not None:
        verdict = "pass" if targets.passed else "fail"
    return G3MetricsReport(
        status="completed" if completed else "partial" if started else "pending",
        expected_cases=artifact.cases, rows=rows, verdict=verdict,
        quality_pass=targets.quality_pass, cost_pass=targets.cost_pass,
    )
