"""F04 — thu trace, tính chi phí, metrics, history và cảnh báo vượt ngưỡng.

Quyết định đã chốt (spec để ngỏ cho plan):
- Percentile: nearest-rank trên latency cấp request.
- Chi phí request = tổng chi phí MỌI attempt; thiếu usage/giá ở một attempt thì
  chi phí request là N/A (None) và chỉ vào `cost_coverage`, không cộng thành 0.
- Cửa sổ cảnh báo: `window_minutes` tính lùi từ lúc đánh giá; vượt ngưỡng khi
  giá trị > ngưỡng (bằng ngưỡng không cảnh báo). Mỗi ngưỡng tối đa một cảnh báo
  trong một cửa sổ để chống trùng.
- Quyền: Engineer chỉ thấy app được cấp; app ngoài phạm vi → 404 như không tồn tại.
"""

from __future__ import annotations

import base64
import math
from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Protocol

from src.models.monitoring import (
    Alert,
    AlertThreshold,
    AlertThresholdCreate,
    AlertThresholdUpdate,
    AttemptRecord,
    Coverage,
    MetricsSummary,
    ModelMetrics,
    RequestInput,
    RequestRecord,
    RequestSummary,
)
from src.models.policy import Actor
from src.services.catalog import CatalogService
from src.services.policy_store import PolicyStore, not_found, require_admin

_MILLION = Decimal(1_000_000)


class AppAccess(Protocol):
    """Quyền app — F02 cung cấp bản thật. None = mọi app (Admin)."""

    def allowed_apps(self, actor: Actor) -> frozenset[str] | None: ...


class StaticAppAccess:
    def __init__(self, grants: dict[str, set[str]] | None = None):
        self._grants = {k: frozenset(v) for k, v in (grants or {}).items()}

    def allowed_apps(self, actor: Actor) -> frozenset[str] | None:
        if actor.role == "platform_admin":
            return None
        return self._grants.get(actor.id, frozenset())


def percentile(sorted_values: list[int], q: float) -> int | None:
    """Nearest-rank; None khi không có dữ liệu."""
    if not sorted_values:
        return None
    rank = max(1, math.ceil(q * len(sorted_values)))
    return sorted_values[rank - 1]


class MonitoringService:
    def __init__(
        self,
        store: PolicyStore,
        catalog: CatalogService,
        access: AppAccess,
        quality_source: Callable[[], dict[str, float]] | None = None,
    ):
        self.store = store
        self.catalog = catalog
        self.access = access
        self.quality_source = quality_source
        self.requests: dict[str, RequestRecord] = {}
        self.thresholds: dict[str, AlertThreshold] = {}
        self.alerts: list[Alert] = []

    # ── ghi (F01 gọi) ──
    def record_request(self, data: RequestInput) -> RequestRecord:
        with self.store.lock:
            if data.id in self.requests:
                raise ValueError("request id đã tồn tại")
            attempts = [self._attempt(i, a) for i, a in enumerate(data.attempts, start=1)]
            costs = [a.cost_usd for a in attempts]
            request_cost = (
                sum(costs, Decimal(0)) if attempts and all(c is not None for c in costs) else None
            )
            models_used: list[str] = []
            for a in attempts:
                if a.model_id not in models_used:
                    models_used.append(a.model_id)
            record = RequestRecord(
                **data.model_dump(exclude={"attempts"}),
                fallback_models=models_used[1:],
                fallback_used=len(models_used) > 1,
                cost_usd=request_cost,
                attempts=attempts,
            )
            self.requests[record.id] = record
            return record.model_copy(deep=True)

    def _attempt(self, number: int, a) -> AttemptRecord:
        total = None
        if a.prompt_tokens is not None and a.completion_tokens is not None:
            total = a.prompt_tokens + a.completion_tokens
        price_from, cost = None, None
        model = self.store.models.get(a.model_id)
        if model is not None and total is not None:
            price = self.catalog.current_price(model, a.dispatched_at)  # giá hiệu lực lúc dispatch
            if price is not None:
                price_from = price.effective_from
                cost = (
                    Decimal(a.prompt_tokens) * price.price_in
                    + Decimal(a.completion_tokens) * price.price_out
                ) / _MILLION
        return AttemptRecord(
            attempt_number=number,
            model_id=a.model_id,
            dispatched_at=a.dispatched_at,
            status=a.status,
            latency_ms=a.latency_ms,
            error_code=a.error_code,
            prompt_tokens=a.prompt_tokens,
            completion_tokens=a.completion_tokens,
            total_tokens=total,
            price_effective_from=price_from,
            cost_usd=cost,
        )

    # ── đọc ──
    def summary(
        self,
        actor: Actor,
        *,
        application_id: str | None = None,
        model_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> MetricsSummary:
        rows = self._scoped(actor, application_id, model_id, since, until)
        return self._summarize(rows)

    def by_model(
        self,
        actor: Actor,
        *,
        application_id: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> list[ModelMetrics]:
        rows = self._scoped(actor, application_id, None, since, until)
        quality = self.quality_source() if self.quality_source else {}
        grouped: dict[str, list[AttemptRecord]] = {}
        for r in rows:
            for a in r.attempts:
                grouped.setdefault(a.model_id, []).append(a)
        out = []
        for mid, attempts in sorted(grouped.items()):
            costs = [a.cost_usd for a in attempts if a.cost_usd is not None]
            with_tokens = [a for a in attempts if a.total_tokens is not None]
            out.append(
                ModelMetrics(
                    model_id=mid,
                    attempts=len(attempts),
                    success_count=sum(a.status == "success" for a in attempts),
                    error_count=sum(a.status in ("error", "timeout") for a in attempts),
                    prompt_tokens=sum(a.prompt_tokens for a in with_tokens) if with_tokens else None,
                    completion_tokens=(
                        sum(a.completion_tokens for a in with_tokens) if with_tokens else None
                    ),
                    total_cost_usd=sum(costs, Decimal(0)) if costs else None,
                    avg_latency_ms=sum(a.latency_ms for a in attempts) / len(attempts),
                    quality=quality.get(mid),
                )
            )
        return out

    def history(
        self,
        actor: Actor,
        *,
        application_id: str | None = None,
        model_id: str | None = None,
        status: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> tuple[list[RequestSummary], str | None]:
        rows = self._scoped(actor, application_id, model_id, since, until)
        if status:
            rows = [r for r in rows if r.status == status]
        rows.sort(key=lambda r: (r.created_at, r.id), reverse=True)  # ổn định theo (created_at, id)
        if cursor:
            at, rid = self._decode_cursor(cursor)
            rows = [r for r in rows if (r.created_at, r.id) < (at, rid)]
        page = rows[:limit]
        next_cursor = self._encode_cursor(page[-1]) if len(rows) > limit else None
        return [self._brief(r) for r in page], next_cursor

    def trace(self, actor: Actor, request_id: str) -> RequestRecord:
        allowed = self.access.allowed_apps(actor)
        record = self.requests.get(request_id)
        if record is None or (allowed is not None and record.application_id not in allowed):
            raise not_found("request")  # không phân biệt "không tồn tại" và "ngoài quyền"
        return record.model_copy(deep=True)

    # ── ngưỡng & cảnh báo ──
    def create_threshold(self, actor: Actor, data: AlertThresholdCreate) -> AlertThreshold:
        require_admin(actor)
        with self.store.lock:
            threshold = AlertThreshold(
                id=self.store.next_id("threshold"),
                created_by=actor.id,
                created_at=self.store.now(),
                **data.model_dump(),
            )
            self.thresholds[threshold.id] = threshold
            self.store.record_audit(
                actor, "alert_threshold.create", "alert_threshold", threshold.id,
                after=threshold.model_dump(mode="json"),
            )
            return threshold.model_copy(deep=True)

    def update_threshold(
        self, actor: Actor, threshold_id: str, data: AlertThresholdUpdate
    ) -> AlertThreshold:
        require_admin(actor)
        with self.store.lock:
            current = self.thresholds.get(threshold_id)
            if current is None:
                raise not_found("ngưỡng cảnh báo")
            updated = current.model_copy(update=data.model_dump(exclude_none=True))
            self.thresholds[threshold_id] = updated
            self.store.record_audit(
                actor, "alert_threshold.update", "alert_threshold", threshold_id,
                before=current.model_dump(mode="json"), after=updated.model_dump(mode="json"),
            )
            return updated.model_copy(deep=True)

    def list_thresholds(self, actor: Actor) -> list[AlertThreshold]:
        require_admin(actor)
        return [t.model_copy(deep=True) for t in self.thresholds.values()]

    def evaluate_alerts(self) -> list[Alert]:
        """Đánh giá mọi ngưỡng đang bật ở thời điểm hiện tại; trả cảnh báo mới."""
        now = self.store.now()
        created: list[Alert] = []
        with self.store.lock:
            for t in self.thresholds.values():
                if not t.enabled:
                    continue
                window_start = now - timedelta(minutes=t.window_minutes)
                if any(
                    a.threshold_id == t.id and a.created_at > window_start for a in self.alerts
                ):
                    continue  # đã cảnh báo trong cửa sổ này
                rows = [
                    r for r in self.requests.values()
                    if window_start <= r.created_at <= now
                    and (t.application_id is None or r.application_id == t.application_id)
                ]
                value = self._metric_value(self._summarize(rows), t.metric)
                if value is None or value <= t.threshold:
                    continue
                alert = Alert(
                    id=self.store.next_id("alert"),
                    threshold_id=t.id,
                    metric=t.metric,
                    measured_value=value,
                    threshold=t.threshold,
                    window_minutes=t.window_minutes,
                    application_id=t.application_id,
                    created_at=now,
                )
                self.alerts.append(alert)
                created.append(alert)
        return [a.model_copy(deep=True) for a in created]

    def list_alerts(self, actor: Actor, application_id: str | None = None) -> list[Alert]:
        allowed = self.access.allowed_apps(actor)
        if application_id is not None and allowed is not None and application_id not in allowed:
            raise not_found("ứng dụng")
        out = []
        for a in reversed(self.alerts):
            if allowed is not None and (a.application_id is None or a.application_id not in allowed):
                continue  # Engineer không thấy cảnh báo toàn hệ thống
            if application_id is not None and a.application_id != application_id:
                continue
            out.append(a.model_copy(deep=True))
        return out

    # ── nội bộ ──
    def _scoped(
        self,
        actor: Actor,
        application_id: str | None,
        model_id: str | None,
        since: datetime | None,
        until: datetime | None,
    ) -> list[RequestRecord]:
        allowed = self.access.allowed_apps(actor)
        if application_id is not None and allowed is not None and application_id not in allowed:
            raise not_found("ứng dụng")
        with self.store.lock:
            rows = list(self.requests.values())
        if allowed is not None:
            rows = [r for r in rows if r.application_id in allowed]
        if application_id is not None:
            rows = [r for r in rows if r.application_id == application_id]
        if model_id is not None:
            rows = [r for r in rows if r.actual_model_id == model_id]
        if since is not None:
            rows = [r for r in rows if r.created_at >= since]
        if until is not None:
            rows = [r for r in rows if r.created_at <= until]
        return rows

    def _summarize(self, rows: list[RequestRecord]) -> MetricsSummary:
        n = len(rows)
        attempts = [a for r in rows for a in r.attempts]
        with_tokens = [a for a in attempts if a.total_tokens is not None]
        known_costs = [r.cost_usd for r in rows if r.cost_usd is not None]
        latencies = sorted(r.latency_ms for r in rows)
        quality = self._request_quality(rows)
        total_cost = sum(known_costs, Decimal(0)) if known_costs else None
        distribution: dict[str, int] = {}
        for r in rows:
            if r.actual_model_id:
                distribution[r.actual_model_id] = distribution.get(r.actual_model_id, 0) + 1
        success = sum(r.status == "success" for r in rows)
        error = sum(r.status == "error" for r in rows)
        return MetricsSummary(
            requests=n,
            success_count=success,
            error_count=error,
            cancelled_count=sum(r.status == "cancelled" for r in rows),
            success_rate=success / n if n else None,
            error_rate=error / n if n else None,
            fallback_rate=sum(r.fallback_used for r in rows) / n if n else None,
            prompt_tokens=sum(a.prompt_tokens for a in with_tokens) if with_tokens else None,
            completion_tokens=sum(a.completion_tokens for a in with_tokens) if with_tokens else None,
            total_tokens=sum(a.total_tokens for a in with_tokens) if with_tokens else None,
            total_cost_usd=total_cost,
            avg_cost_per_request_usd=total_cost / len(known_costs) if known_costs else None,
            cost_coverage=Coverage(known=len(known_costs), total=n),
            avg_latency_ms=sum(latencies) / n if n else None,
            p50_latency_ms=percentile(latencies, 0.50),
            p95_latency_ms=percentile(latencies, 0.95),
            model_distribution=distribution,
            quality=quality,
        )

    def _request_quality(self, rows: list[RequestRecord]) -> float | None:
        if not self.quality_source:
            return None
        by_model = self.quality_source()
        scores = [by_model[r.actual_model_id] for r in rows if r.actual_model_id in by_model]
        return sum(scores) / len(scores) if scores else None

    @staticmethod
    def _metric_value(summary: MetricsSummary, metric: str) -> Decimal | None:
        raw = {
            "total_cost_usd": summary.total_cost_usd,
            "avg_cost_per_request_usd": summary.avg_cost_per_request_usd,
            "avg_latency_ms": summary.avg_latency_ms,
            "p95_latency_ms": summary.p95_latency_ms,
        }[metric]
        return None if raw is None else Decimal(str(raw))

    @staticmethod
    def _brief(r: RequestRecord) -> RequestSummary:
        return RequestSummary(
            id=r.id,
            application_id=r.application_id,
            created_at=r.created_at,
            status=r.status,
            difficulty=r.difficulty,
            selected_model_id=r.selected_model_id,
            actual_model_id=r.actual_model_id,
            fallback_used=r.fallback_used,
            latency_ms=r.latency_ms,
            cost_usd=r.cost_usd,
            policy_version=r.policy_version,
        )

    @staticmethod
    def _encode_cursor(r: RequestRecord) -> str:
        return base64.urlsafe_b64encode(f"{r.created_at.isoformat()}|{r.id}".encode()).decode()

    @staticmethod
    def _decode_cursor(cursor: str) -> tuple[datetime, str]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode()).decode()
            iso, rid = raw.split("|", 1)
            return datetime.fromisoformat(iso), rid
        except (ValueError, UnicodeDecodeError) as exc:
            from src.services.policy_store import PolicyError

            raise PolicyError(400, "VALIDATION_ERROR", "cursor không hợp lệ") from exc
