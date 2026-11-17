"""Kiểu dữ liệu F04 — request/attempt trace, metrics, ngưỡng và cảnh báo.

Quy ước "thiếu dữ liệu": giá trị chưa xác định là `None` (hiển thị N/A), không
bao giờ là 0. Số 0 chỉ dùng khi đã đo/tính được bằng 0.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

RequestStatus = Literal["success", "error", "cancelled"]
AttemptStatus = Literal["success", "timeout", "error", "cancelled"]
AlertMetric = Literal["total_cost_usd", "avg_cost_per_request_usd", "avg_latency_ms", "p95_latency_ms"]


class AttemptInput(BaseModel):
    """Một lượt dispatch thực sự tới provider — F01 báo cho F04."""

    model_id: str
    dispatched_at: datetime
    status: AttemptStatus
    latency_ms: int = Field(ge=0)
    error_code: str | None = None
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)


class RequestInput(BaseModel):
    """Một request logic đã qua router. Không chứa prompt/response/credential."""

    id: str
    application_id: str
    created_at: datetime
    status: RequestStatus
    latency_ms: int = Field(ge=0)
    policy_version: str | None = None
    task_type: str | None = None
    difficulty: Literal["easy", "medium", "hard"] | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    selected_model_id: str | None = None
    actual_model_id: str | None = None
    routing_reason: str | None = None
    pii_masked_count: int | None = Field(default=None, ge=0)
    error_code: str | None = None
    attempts: list[AttemptInput] = Field(default_factory=list)


class AttemptRecord(BaseModel):
    attempt_number: int
    model_id: str
    dispatched_at: datetime
    status: AttemptStatus
    latency_ms: int
    error_code: str | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    price_effective_from: datetime | None  # bản giá F03 đã dùng để tính
    cost_usd: Decimal | None


class RequestRecord(BaseModel):
    id: str
    application_id: str
    created_at: datetime
    status: RequestStatus
    latency_ms: int
    policy_version: str | None
    task_type: str | None
    difficulty: str | None
    confidence: float | None
    selected_model_id: str | None
    actual_model_id: str | None
    routing_reason: str | None
    fallback_models: list[str]
    fallback_used: bool
    pii_masked_count: int | None
    error_code: str | None
    cost_usd: Decimal | None
    attempts: list[AttemptRecord]


class RequestSummary(BaseModel):
    id: str
    application_id: str
    created_at: datetime
    status: RequestStatus
    difficulty: str | None
    selected_model_id: str | None
    actual_model_id: str | None
    fallback_used: bool
    latency_ms: int
    cost_usd: Decimal | None
    policy_version: str | None


class Coverage(BaseModel):
    """Phạm vi dữ liệu tính được: `known` trên tổng `total` request."""

    known: int
    total: int


class MetricsSummary(BaseModel):
    requests: int
    success_count: int
    error_count: int
    cancelled_count: int
    success_rate: float | None
    error_rate: float | None
    fallback_rate: float | None
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    total_cost_usd: Decimal | None
    avg_cost_per_request_usd: Decimal | None
    cost_coverage: Coverage
    avg_latency_ms: float | None
    p50_latency_ms: int | None
    p95_latency_ms: int | None
    model_distribution: dict[str, int]
    quality: float | None = None  # N/A khi chưa có nguồn đánh giá


class ModelMetrics(BaseModel):
    model_id: str
    attempts: int
    success_count: int
    error_count: int
    prompt_tokens: int | None
    completion_tokens: int | None
    total_cost_usd: Decimal | None
    avg_latency_ms: float | None
    quality: float | None = None


class AlertThresholdCreate(BaseModel):
    metric: AlertMetric
    threshold: Decimal = Field(ge=0)
    window_minutes: int = Field(gt=0, le=60 * 24 * 30)
    application_id: str | None = None  # None = toàn hệ thống
    enabled: bool = True


class AlertThresholdUpdate(BaseModel):
    threshold: Decimal | None = Field(default=None, ge=0)
    window_minutes: int | None = Field(default=None, gt=0, le=60 * 24 * 30)
    enabled: bool | None = None


class AlertThreshold(BaseModel):
    id: str
    metric: AlertMetric
    threshold: Decimal
    window_minutes: int
    application_id: str | None
    enabled: bool
    created_by: str
    created_at: datetime


class Alert(BaseModel):
    id: str
    threshold_id: str
    metric: AlertMetric
    measured_value: Decimal
    threshold: Decimal
    window_minutes: int
    application_id: str | None
    created_at: datetime
