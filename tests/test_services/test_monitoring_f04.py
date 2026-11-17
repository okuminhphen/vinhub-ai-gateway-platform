"""Nghiệm thu F04: chi phí theo giá hiệu lực, metrics, history, trace, phân quyền, cảnh báo."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.models.monitoring import (
    AlertThresholdCreate,
    AttemptInput,
    RequestInput,
)
from src.models.policy import Actor, ModelCreate, ModelUpdate, PriceInput, ProviderCreate
from src.services.catalog import CatalogService
from src.services.monitoring import MonitoringService, StaticAppAccess, percentile
from src.services.policy_store import PolicyError, PolicyStore

T0 = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
ADMIN = Actor(id="admin_1", role="platform_admin")
ENG_A = Actor(id="eng_a", role="ai_engineer")


class Env:
    def __init__(self):
        self.now = T0 + timedelta(hours=2)
        self.store = PolicyStore(clock=lambda: self.now)
        self.catalog = CatalogService(self.store)
        self.mon = MonitoringService(
            self.store, self.catalog, StaticAppAccess({"eng_a": {"app_a"}})
        )
        prov = self.catalog.create_provider(
            ADMIN, ProviderCreate(name="P", base_url="u", secret_ref="K")
        )
        # giá model_1: $1/$2 từ T0; đổi thành $10/$20 từ T0+1h
        self.m1 = self.catalog.create_model(
            ADMIN,
            ModelCreate(
                provider_id=prov.id, model_name="m1",
                price=PriceInput(price_in=Decimal(1), price_out=Decimal(2), effective_from=T0),
            ),
        ).id
        self.catalog.update_model(
            ADMIN, self.m1,
            ModelUpdate(price=PriceInput(price_in=Decimal(10), price_out=Decimal(20),
                                         effective_from=T0 + timedelta(hours=1))),
        )
        self.m2 = self.catalog.create_model(ADMIN, ModelCreate(provider_id=prov.id, model_name="m2")).id  # chưa có giá

    def req(self, rid, app="app_a", at=T0, status="success", latency=100, attempts=None, **kw):
        attempts = attempts if attempts is not None else [
            AttemptInput(model_id=self.m1, dispatched_at=at, status="success", latency_ms=latency,
                         prompt_tokens=1_000_000, completion_tokens=500_000)
        ]
        return self.mon.record_request(RequestInput(
            id=rid, application_id=app, created_at=at, status=status, latency_ms=latency,
            policy_version="policy_v1", actual_model_id=attempts[-1].model_id if attempts else None,
            selected_model_id=attempts[0].model_id if attempts else None, attempts=attempts, **kw,
        ))


@pytest.fixture
def env():
    return Env()


def test_cost_uses_price_effective_at_dispatch(env):
    before = env.req("r1", at=T0 + timedelta(minutes=10))
    after = env.req("r2", at=T0 + timedelta(hours=1, minutes=10))
    assert before.cost_usd == Decimal("2")  # 1M*$1 + 0.5M*$2
    assert after.cost_usd == Decimal("20")  # 1M*$10 + 0.5M*$20
    assert before.attempts[0].price_effective_from == T0
    # đổi giá sau đó không làm đổi chi phí đã ghi
    assert env.mon.trace(ADMIN, "r1").cost_usd == Decimal("2")


def test_missing_price_or_usage_gives_na_not_zero(env):
    no_price = env.req("r1", attempts=[AttemptInput(model_id=env.m2, dispatched_at=T0, status="success", latency_ms=50, prompt_tokens=10, completion_tokens=5)])
    no_usage = env.req("r2", attempts=[AttemptInput(model_id=env.m1, dispatched_at=T0, status="success", latency_ms=50)])
    assert no_price.cost_usd is None and no_usage.cost_usd is None
    s = env.mon.summary(ADMIN)
    assert s.total_cost_usd is None and s.avg_cost_per_request_usd is None
    assert s.cost_coverage.known == 0 and s.cost_coverage.total == 2


def test_partial_cost_reports_coverage(env):
    env.req("r1")
    env.req("r2", attempts=[AttemptInput(model_id=env.m1, dispatched_at=T0, status="success", latency_ms=50)])
    s = env.mon.summary(ADMIN)
    assert s.total_cost_usd == Decimal("2") and s.cost_coverage.known == 1 and s.cost_coverage.total == 2
    assert s.avg_cost_per_request_usd == Decimal("2")


def test_summary_counts_rates_and_percentiles(env):
    for i, lat in enumerate([100, 200, 300, 400, 1000]):
        env.req(f"r{i}", latency=lat, status="error" if i == 4 else "success")
    s = env.mon.summary(ADMIN)
    assert (s.requests, s.success_count, s.error_count) == (5, 4, 1)
    assert s.success_rate == 0.8 and s.error_rate == 0.2
    assert (s.p50_latency_ms, s.p95_latency_ms, s.avg_latency_ms) == (300, 1000, 400)
    assert s.model_distribution == {env.m1: 5}


def test_empty_window_is_not_zero(env):
    s = env.mon.summary(ADMIN)
    assert s.requests == 0 and s.success_rate is None and s.p95_latency_ms is None
    assert s.total_tokens is None and s.quality is None
    assert percentile([], 0.5) is None


def test_fallback_counts_one_request_but_two_attempts(env):
    r = env.req("r1", attempts=[
        AttemptInput(model_id=env.m2, dispatched_at=T0, status="timeout", latency_ms=800),
        AttemptInput(model_id=env.m1, dispatched_at=T0, status="success", latency_ms=200,
                     prompt_tokens=1000, completion_tokens=1000),
    ], latency=1000)
    assert r.fallback_used and r.fallback_models == [env.m1]
    assert r.cost_usd is None  # attempt timeout không có usage → chi phí request chưa xác định
    s = env.mon.summary(ADMIN)
    assert s.requests == 1 and s.fallback_rate == 1.0
    by_model = {m.model_id: m for m in env.mon.by_model(ADMIN)}
    assert by_model[env.m2].error_count == 1 and by_model[env.m1].success_count == 1


def test_engineer_scope_is_enforced_everywhere(env):
    env.req("ra", app="app_a")
    env.req("rb", app="app_b")
    assert env.mon.summary(ENG_A).requests == 1
    assert env.mon.summary(ADMIN).requests == 2
    assert [r.id for r in env.mon.history(ENG_A)[0]] == ["ra"]
    assert env.mon.trace(ENG_A, "ra").id == "ra"
    for call in (
        lambda: env.mon.trace(ENG_A, "rb"),
        lambda: env.mon.summary(ENG_A, application_id="app_b"),
        lambda: env.mon.history(ENG_A, application_id="app_b"),
        lambda: env.mon.trace(ENG_A, "ghost"),
    ):
        with pytest.raises(PolicyError) as exc:
            call()
        assert exc.value.status == 404  # ngoài quyền giống hệt không tồn tại


def test_history_cursor_is_stable_and_complete(env):
    for i in range(5):
        env.req(f"r{i}", at=T0 + timedelta(minutes=i))
    page1, cur = env.mon.history(ADMIN, limit=2)
    page2, cur2 = env.mon.history(ADMIN, limit=2, cursor=cur)
    page3, cur3 = env.mon.history(ADMIN, limit=2, cursor=cur2)
    assert [r.id for r in page1 + page2 + page3] == ["r4", "r3", "r2", "r1", "r0"]
    assert cur3 is None
    with pytest.raises(PolicyError):
        env.mon.history(ADMIN, cursor="garbage")


def test_alerts_below_equal_above_threshold_and_scope(env):
    env.now = T0 + timedelta(minutes=30)
    env.req("r1", at=T0 + timedelta(minutes=5), latency=500)
    t_eq = env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="avg_latency_ms", threshold=Decimal(500), window_minutes=60, application_id="app_a"))
    t_below = env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="avg_latency_ms", threshold=Decimal(501), window_minutes=60))
    t_above = env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="avg_latency_ms", threshold=Decimal(499), window_minutes=60, application_id="app_a"))
    t_other = env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="total_cost_usd", threshold=Decimal(1), window_minutes=60, application_id="app_b"))
    fired = env.mon.evaluate_alerts()
    assert {a.threshold_id for a in fired} == {t_above.id}  # bằng/dưới ngưỡng và app khác không cảnh báo
    assert fired[0].measured_value == Decimal(500) and fired[0].application_id == "app_a"
    assert t_eq.id not in {a.threshold_id for a in fired} and t_below.id and t_other.id
    assert env.mon.evaluate_alerts() == []  # chống trùng trong cùng cửa sổ
    assert [a.id for a in env.mon.list_alerts(ENG_A)] == [fired[0].id]
    assert env.mon.list_alerts(ENG_A, "app_a")
    with pytest.raises(PolicyError):
        env.mon.list_alerts(ENG_A, "app_b")


def test_alert_ignores_requests_outside_window_and_missing_data(env):
    env.now = T0 + timedelta(hours=5)
    env.req("old", at=T0, latency=9999)
    env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="p95_latency_ms", threshold=Decimal(1000), window_minutes=30))
    env.mon.create_threshold(ADMIN, AlertThresholdCreate(metric="total_cost_usd", threshold=Decimal(0), window_minutes=30))
    env.req("nocost", at=env.now - timedelta(minutes=1), attempts=[AttemptInput(model_id=env.m1, dispatched_at=env.now, status="success", latency_ms=5)])
    assert env.mon.evaluate_alerts() == []  # request cũ ngoài cửa sổ; thiếu chi phí không thành 0


def test_only_admin_manages_thresholds(env):
    with pytest.raises(PolicyError) as exc:
        env.mon.create_threshold(ENG_A, AlertThresholdCreate(metric="total_cost_usd", threshold=Decimal(1), window_minutes=5))
    assert exc.value.status == 403
