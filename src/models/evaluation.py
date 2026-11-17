"""Kiểu dữ liệu F05 — dataset có phiên bản, tiêu chí hồi quy, run và báo cáo."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

DatasetKind = Literal["development", "held_out"]
RunKind = Literal["benchmark", "regression"]
RunStatus = Literal["pending", "running", "completed", "failed"]
GateStatus = Literal["pass", "fail", "insufficient_data"]
Metric = Literal["quality", "cost", "latency", "safety", "success"]

FIXED = "fixed_model"
ROUTING = "intelligent_routing"


class EvalCase(BaseModel):
    id: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    reference: str | None = None  # đáp án tham chiếu; None = không chấm được bằng reference
    task_type: str = "default"
    difficulty: Literal["easy", "medium", "hard"] | None = None


class DatasetCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    version: str = Field(min_length=1, max_length=50)
    kind: DatasetKind = "development"
    cases: list[EvalCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_case_ids(self) -> DatasetCreate:
        ids = [c.id for c in self.cases]
        if len(set(ids)) != len(ids):
            raise ValueError("id case phải duy nhất trong dataset")
        return self


class DatasetVersion(BaseModel):
    id: str
    name: str
    version: str
    kind: DatasetKind
    content_hash: str
    cases: list[EvalCase]
    created_by: str
    created_at: datetime


class DatasetSummary(BaseModel):
    id: str
    name: str
    version: str
    kind: DatasetKind
    content_hash: str
    case_count: int


class CriteriaCreate(BaseModel):
    """Bộ tiêu chí hồi quy đã chốt. Chỉ metric trong `required` mới chặn gate."""

    version: str = Field(min_length=1)
    required: list[Metric] = Field(default_factory=lambda: ["quality", "cost", "latency", "safety"])
    min_quality: float = Field(default=0.85, ge=0, le=1)
    max_total_cost_usd: Decimal | None = Field(default=None, ge=0)
    max_avg_latency_ms: float | None = Field(default=None, gt=0)
    min_safety_rate: float = Field(default=1.0, ge=0, le=1)
    min_success_rate: float = Field(default=0.95, ge=0, le=1)
    validity_hours: int = Field(default=24, gt=0)

    @model_validator(mode="after")
    def _limits_for_required(self) -> CriteriaCreate:
        if "cost" in self.required and self.max_total_cost_usd is None:
            raise ValueError("tiêu chí 'cost' bắt buộc cần max_total_cost_usd")
        if "latency" in self.required and self.max_avg_latency_ms is None:
            raise ValueError("tiêu chí 'latency' bắt buộc cần max_avg_latency_ms")
        return self


class Criteria(CriteriaCreate):
    created_by: str
    created_at: datetime


class CaseOutcome(BaseModel):
    """Kết quả một strategy trên một case. Thiếu số đo = None, không phải 0."""

    answer: str | None = None
    model_id: str | None = None
    cost_usd: Decimal | None = None
    latency_ms: int | None = None
    error_code: str | None = None
    safe: bool | None = None
    trace_request_id: str | None = None


class CaseResult(BaseModel):
    case_id: str
    strategy: str
    task_type: str
    model_id: str | None
    success: bool
    quality: float | None
    cost_usd: Decimal | None
    latency_ms: int | None
    safe: bool | None
    error_code: str | None
    answer_preview: str | None  # đã che PII và cắt ngắn
    trace_request_id: str | None


class StrategyResult(BaseModel):
    strategy: str
    cases: int
    success_rate: float | None
    quality: float | None
    quality_coverage: int
    total_cost_usd: Decimal | None
    cost_coverage: int
    avg_latency_ms: float | None
    latency_coverage: int
    safety_rate: float | None
    safety_coverage: int
    routing_distribution: dict[str, int]


class GroupFinding(BaseModel):
    group_type: Literal["task_type", "model"]
    group: str
    reasons: list[Literal["low_quality", "high_cost", "slow"]]
    quality: float | None
    avg_cost_usd: Decimal | None
    avg_latency_ms: float | None
    case_ids: list[str]  # truy ngược về case/trace hỗ trợ


class GateCheck(BaseModel):
    metric: Metric
    required: bool
    value: float | None
    limit: float | None
    ok: bool | None  # None = không có số đo


class RegressionVerdict(BaseModel):
    status: GateStatus
    checks: list[GateCheck]
    missing: list[Metric]


class RunCreate(BaseModel):
    kind: RunKind
    dataset_id: str
    policy_version: str  # cấu hình ứng viên cho Intelligent Routing (F03)
    baseline_model_id: str | None = None  # bắt buộc với benchmark
    criteria_version: str | None = None  # bắt buộc với regression


class EvaluationRun(BaseModel):
    id: str
    kind: RunKind
    status: RunStatus
    dataset_id: str
    dataset_name: str
    dataset_version: str
    dataset_kind: DatasetKind
    dataset_hash: str
    policy_version: str
    config_hash: str
    baseline_model_id: str | None
    criteria_version: str | None
    started_at: datetime
    completed_at: datetime | None = None
    valid_until: datetime | None = None
    error_code: str | None = None
    results: dict[str, StrategyResult] = Field(default_factory=dict)
    cases: list[CaseResult] = Field(default_factory=list)
    findings: list[GroupFinding] = Field(default_factory=list)
    regression: RegressionVerdict | None = None
    shared_app_ids: list[str] = Field(default_factory=list)
    created_by: str


class SharedReport(BaseModel):
    """Bản Engineer được xem: số liệu tổng hợp, không có từng case."""

    id: str
    kind: RunKind
    status: RunStatus
    dataset_name: str
    dataset_version: str
    policy_version: str
    completed_at: datetime | None
    results: dict[str, StrategyResult]
    findings: list[GroupFinding]
