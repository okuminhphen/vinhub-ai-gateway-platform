"""Gói cấu hình theo app mà FastAPI trả cho Gateway Go (specs/013-go-gateway, FR-013-04, 05).

Gói chỉ có tên tham chiếu của key provider, không bao giờ có giá trị key.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.models.guardrail import GuardrailPolicySnapshot
from src.models.policy import FallbackError, InjectionAction
from src.services.smart_routing.contracts import ModelCapabilityFlags, SmartRoutingObjective

# Năm hãng có mẫu payload trong gateway/testdata/golden/providers.
GatewayVendor = Literal["openai", "gemini", "anthropic", "deepseek", "alibaba"]
UnsupportedReason = Literal[
    "legacy_policy",  # policy đời cũ, chọn model theo easy/medium/hard thay vì router IRT
    "routing_experiment",  # app nằm trong F05_ROUTING_EXPERIMENT_LIVE_APPS
    "custom_regex",  # guardrail có regex do Admin tự viết theo cú pháp của Python
    "unsupported_vendor",  # app được phép gọi model của hãng ngoài GatewayVendor
    "response_cache",  # Go mới tự gỡ sau khi kiểm tra gói và kho cache
    "fault_injection",  # app thử lỗi trong F01_FAULT_INJECTION_APP_IDS
    "trace_pipeline",  # TRACE_ASYNC_ENABLED đang tắt nên không ai đọc trace mà Go gửi qua Redis
]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True)


class GatewayPrice(_Frozen):
    id: int | None
    price_in: Decimal | None
    price_out: Decimal | None
    effective_from: datetime


class GatewayModel(_Frozen):
    """Một model đang bật trong catalog. `vendor` rỗng nghĩa là app này không gọi được."""

    id: str
    model_name: str
    provider_id: str
    external: bool
    vendor: GatewayVendor | None
    secret_ref: str | None
    context_limit: int | None
    output_token_limit: int | None
    capabilities: ModelCapabilityFlags
    # Xếp theo thời điểm hiệu lực. Go chọn giá theo giờ của từng request.
    prices: tuple[GatewayPrice, ...]
    # Giá công khai, chỉ dùng để ước tính khi catalog chưa có giá.
    reference_price_in: Decimal | None
    reference_price_out: Decimal | None


class GatewayLimits(_Frozen):
    """Mức nhỏ hơn giữa giới hạn của server và của policy."""

    max_input_tokens: int
    request_timeout_ms: int
    attempt_timeout_ms: int
    max_cost_usd: Decimal


class GatewaySafetyRules(_Frozen):
    version: str
    patterns_sha256: str


class GatewayResponseCache(_Frozen):
    ready: bool
    ttl_seconds: int
    fingerprint: str
    auto_fingerprint: str


class GatewayConfig(_Frozen):
    application_id: str
    loaded_at: datetime
    # Khóa Redis giữ mã phiên bản cache và mã lúc dựng gói. Mã trong Redis khác đi thì gói này đã cũ.
    cache_version_key: str | None
    cache_version: str | None
    # Còn lý do nào sau khi kiểm tra khả năng dùng cache thì Go chuyển request sang Python.
    unsupported: tuple[UnsupportedReason, ...]
    policy_version: str
    config_hash: str
    # Chỉ có khi policy bật cache phản hồi.
    activation_id: str | None
    response_cache: GatewayResponseCache | None = Field(default=None, exclude_if=lambda value: value is None)
    runtime_fingerprint: str
    safety_rules: GatewaySafetyRules
    allow_external_egress: bool
    limits: GatewayLimits
    objective: SmartRoutingObjective | None
    fallback_on: tuple[FallbackError, ...]
    injection_action: InjectionAction
    response_pii_filter: Literal["off", "mask", "block"]
    guardrails: tuple[GuardrailPolicySnapshot, ...]
    models: tuple[GatewayModel, ...]
