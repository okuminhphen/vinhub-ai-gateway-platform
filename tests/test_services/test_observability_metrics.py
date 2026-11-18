from datetime import UTC, datetime
from decimal import Decimal

from src.services.observability import (
    VersionedPricing,
    metrics_by_model,
    metrics_summary,
)
from src.services.observability_access import CallerContext


def instant(hour, minute=0):
    return datetime(2026, 11, 16, hour, minute, tzinfo=UTC)


def test_fallback_is_one_request_and_two_attributed_attempts(f04_store, f04_pricing, f04_admin):
    summary = metrics_summary(f04_store, f04_admin, f04_pricing, start=instant(8), end=instant(8, 1))
    assert summary.total_requests == summary.successful_requests == summary.fallback_count == 1
    assert summary.total_tokens == 590
    assert summary.prompt_tokens == 240
    assert summary.completion_tokens == 350
    assert summary.total_cost_usd == summary.average_cost_usd == Decimal("0.0051")
    assert summary.p50_latency_ms == summary.p95_latency_ms == 11620
    assert {row.model_id: row.request_count for row in summary.model_distribution} == {"model_balanced": 1}

    models = metrics_by_model(f04_store, f04_admin, f04_pricing, start=instant(8), end=instant(8, 1))
    balanced, strong = models
    assert (balanced.model_id, strong.model_id) == ("model_balanced", "model_strong")
    assert balanced.total_requests == strong.total_requests == 1
    assert balanced.total_attempts == strong.total_attempts == 1
    assert (balanced.total_tokens, strong.total_tokens) == (470, 120)
    assert balanced.total_cost_usd == Decimal("0.0042")
    assert strong.total_cost_usd == Decimal("0.0009")
    assert strong.timeout_count == 1 and strong.error_rate == 1
    assert balanced.p95_latency_ms == 1500


def test_pricing_uses_dispatch_time_and_preserves_response_usage(f04_store, f04_pricing):
    _, retry, cancelled, missing_price, zero = f04_store.snapshot(None)
    priced = f04_pricing.price_trace(retry)
    assert [a.estimated_cost_usd for a in priced.attempts] == [Decimal("0.00118"), Decimal("0.0014")]
    assert priced.estimated_cost_usd == Decimal("0.00258")
    assert priced.usage == retry.attempts[1].usage
    assert f04_pricing.price_trace(cancelled).estimated_cost_usd is None
    assert f04_pricing.price_trace(missing_price).attempts[0].estimated_cost_usd is None
    assert f04_pricing.price_trace(zero).estimated_cost_usd == 0
    assert VersionedPricing(()).price_trace(zero).estimated_cost_usd is None

    attempts = (retry.attempts[0].model_copy(update={"usage": None}), retry.attempts[1])
    no_usage = f04_pricing.price_trace(retry.model_copy(update={"attempts": attempts}))
    assert no_usage.attempts[0].estimated_cost_usd is None
    assert no_usage.estimated_cost_usd is None


def test_p50_p95_rates_and_partial_coverage_are_scoped(f04_store, f04_pricing):
    engineer = CallerContext(role="ai_engineer", application_ids={"app_001"})
    summary = metrics_summary(f04_store, engineer, f04_pricing)
    assert summary.total_requests == 3
    assert summary.successful_requests == 2
    assert summary.cancelled_count == 1 and summary.error_count == 0
    assert summary.success_rate == 2 / 3 and summary.fallback_rate == 1 / 3
    assert summary.p50_latency_ms == 1320 and summary.p95_latency_ms == 11620
    assert summary.total_cost_usd == Decimal("0.00768")
    assert summary.average_cost_usd == Decimal("0.00384")
    assert summary.coverage.cost_attempts.model_dump() == {"available": 4, "total": 4}
    assert summary.coverage.cost_requests.model_dump() == {"available": 2, "total": 3}
    assert {row.model_id: row.request_count for row in summary.model_distribution} == {"model_balanced": 2, None: 1}

    by_model = metrics_by_model(f04_store, engineer, f04_pricing, model_id="model_balanced")
    (balanced,) = by_model
    assert balanced.total_requests == 2 and balanced.total_attempts == 3
    assert balanced.failed_count == 1 and balanced.error_rate == 1 / 3


def test_empty_window_zero_and_missing_metrics_are_distinct(f04_store, f04_pricing, f04_admin):
    empty = metrics_summary(f04_store, f04_admin, f04_pricing, start=instant(10), end=instant(11))
    assert empty.total_requests == 0
    assert empty.total_tokens is empty.total_cost_usd is empty.p95_latency_ms is empty.success_rate is None
    assert empty.coverage.latency.total == 0
    zero = metrics_summary(f04_store, f04_admin, f04_pricing, application_id="app_002", start=instant(9))
    assert zero.total_requests == 1
    assert zero.total_tokens == zero.total_cost_usd == zero.p95_latency_ms == 0
    partial = metrics_summary(f04_store, f04_admin, f04_pricing, application_id="app_002")
    assert partial.total_requests == 2 and partial.total_tokens == 40
    assert partial.total_cost_usd == 0 and partial.average_cost_usd == 0 and partial.p95_latency_ms == 0
    assert partial.coverage.cost_attempts.model_dump() == {"available": 1, "total": 2}
    assert partial.coverage.latency.model_dump() == {"available": 1, "total": 2}
    missing = metrics_summary(f04_store, f04_admin, f04_pricing, application_id="app_002", end=instant(9))
    assert missing.total_requests == missing.error_count == 1
    assert missing.total_cost_usd is missing.average_cost_usd is missing.p95_latency_ms is None


def test_model_filter_counts_only_matching_attempts(f04_store, f04_pricing, f04_admin):
    summary = metrics_summary(f04_store, f04_admin, f04_pricing, model_id="model_strong")
    assert summary.total_requests == 2
    assert summary.error_count == summary.successful_requests == summary.fallback_count == 1
    assert summary.total_tokens == 160
    assert summary.total_cost_usd == Decimal("0.0009")
    assert summary.average_cost_usd == Decimal("0.0009")


def test_quality_uses_source_and_application_scope(f04_store, f04_pricing, f04_quality, f04_admin):
    def quality_for(caller, **filters):
        return metrics_by_model(
            f04_store, caller, f04_pricing, model_id="model_balanced", quality=f04_quality, **filters
        )[0].quality

    engineer_a = CallerContext(role="ai_engineer", application_ids={"app_001"})
    engineer_b = CallerContext(role="ai_engineer", application_ids={"app_002"})
    quality = quality_for(engineer_a)
    assert [(row.score, row.source, row.application_id) for row in quality] == [(0.9, "fixture_eval", "app_001")]
    assert quality_for(engineer_b) is None
    assert quality_for(f04_admin) == quality
    assert quality_for(f04_admin, application_id="app_002") is None
