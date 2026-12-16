"""Kiểu dữ liệu vào / ra của dịch vụ HTTP (pydantic)."""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RouteRequest(BaseModel):
    """Chấp nhận cả kiểu OpenAI (messages) lẫn kiểu đơn giản (question)."""
    model: str | None = Field(default="auto", description="'auto' để router chọn; tên model để đi thẳng")
    messages: list[dict[str, Any]] | None = None
    question: str | None = None
    system: str | None = None
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any | None = None
    choices: list[str] | None = None
    response_format: dict[str, Any] | None = None
    stream: bool | None = None
    tau: float | None = Field(default=None, gt=0.0, le=1.0, description="ngưỡng chất lượng, ghi đè chế độ")
    mode: str | None = Field(default=None, description="sieu_tiet_kiem | tiet_kiem | can_bang | dam_bao | dam_bao_cao")
    selection_rule: str | None = Field(default=None, description="lambda (mặc định v3) | threshold")
    candidates: list[str] | None = Field(default=None, description="chỉ chọn trong các model này (tên trong sổ hoặc api_model)")
    metadata: dict[str, Any] | None = Field(default=None, description="app_id, max_latency_ms, max_cost_usd, allowed_providers")

    model_config = {"extra": "allow"}


class RouteResponse(BaseModel):
    model: str
    api_model: str | None
    vendor: str | None
    direct_bypass: bool
    mode: str
    mode_source: str
    tau: float | None
    predicted_group: str | None = None
    P: dict[str, float]
    p_group: dict[str, float]
    a: float | None
    b: float | None
    do_giong: float | None = None
    ngoai_pham_vi: bool = False
    reason: str
    fallback: bool
    hitl_required: bool
    fallback_chain: list[str]
    rejected_models: dict[str, list[str]]
    est_latency_s: dict[str, float | None]
    est_cost_usd: dict[str, float]
    max_latency_s: float | None
    max_cost_usd: float | None
    signals: dict[str, Any]
    latency_ms: float
    router_version: str
    registry_version: str


class LatencyReport(BaseModel):
    model: str
    latency_s: float | None = None
    ttfat_s: float | None = None
    out_tokens: int | None = Field(default=None, ge=0)
    answer_chars: int | None = Field(default=None, ge=0)
    timed_out: bool = False


class RegistryPatch(BaseModel):
    """Bật / tắt một model trong sổ (chỉ với token admin)."""
    name: str
    enabled: bool
