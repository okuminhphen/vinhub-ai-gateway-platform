from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from src.models.observability import AlertThresholdConfig, AlertThresholdPatch


def instant(hour=7, minute=0, day=16):
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


def configure(monitor, metric, threshold, app_id="app_001", hours=1):
    return monitor.create(
        AlertThresholdConfig(
            metric=metric,
            threshold=Decimal(threshold),
            application_id=app_id,
            window_hours=hours,
        )
    )


@pytest.mark.parametrize(
    ("metric", "threshold", "expected"),
    [
        ("total_cost_usd", "0.00769", None),
        ("total_cost_usd", "0.00768", None),
        ("total_cost_usd", "0.00767", "0.00768"),
        ("p95_latency_ms", "11621", None),
        ("p95_latency_ms", "11620", None),
        ("p95_latency_ms", "11619", "11620"),
    ],
)
def test_only_strictly_over_threshold_alerts(f04_alert_monitor, f04_clock, metric, threshold, expected):
    configure(f04_alert_monitor, metric, threshold)
    f04_clock.now = instant(8, 59)
    assert f04_alert_monitor.evaluate() == ()
    f04_clock.now = instant(9)
    alerts = f04_alert_monitor.evaluate()
    if expected is None:
        assert alerts == ()
        return
    (alert,) = alerts
    assert (alert.window_start, alert.window_end) == (instant(8), instant(9))
    assert alert.measured_value == Decimal(expected)
    assert alert.threshold == Decimal(threshold)
    assert alert.unit == ("USD" if metric == "total_cost_usd" else "ms")


def test_day_window_is_utc_half_open_and_keeps_request_time(f04_alert_monitor, f04_clock, f04_store):
    from src.services.observability import ingest_trace

    f04_clock.now = instant(18, day=15)
    configure(f04_alert_monitor, "p95_latency_ms", "1", hours=24)
    ingest_trace(
        f04_store,
        {
            "id": "req_at_midnight",
            "application_id": "app_001",
            "created_at": instant(0, day=17),
            "status": "success",
            "latency_ms": 25_000,
        },
    )
    f04_clock.now = instant(23, 59)
    assert f04_alert_monitor.evaluate() == ()
    f04_clock.now = datetime(2026, 11, 17, 7, tzinfo=timezone(timedelta(hours=7)))
    (alert,) = f04_alert_monitor.evaluate()
    assert (alert.window_start, alert.window_end) == (instant(0), instant(0, day=17))
    assert alert.measured_value == Decimal("11620")


def test_partial_and_empty_windows_do_not_alert(f04_alert_monitor, f04_clock, f04_store):
    from src.services.observability import ingest_trace

    configure(f04_alert_monitor, "total_cost_usd", "0.00001", None)
    configure(f04_alert_monitor, "p95_latency_ms", "100", None)
    configure(f04_alert_monitor, "total_cost_usd", "0.00001", "app_001")
    ingest_trace(
        f04_store,
        {
            "id": "req_known_latency",
            "application_id": "app_001",
            "created_at": instant(7, 45),
            "status": "success",
            "latency_ms": 1000,
        },
    )
    ingest_trace(
        f04_store,
        {
            "id": "req_known_cost",
            "application_id": "app_001",
            "created_at": instant(9, 30),
            "status": "success",
            "latency_ms": 30,
            "attempts": [
                {
                    "model_id": "model_balanced",
                    "attempt_number": 1,
                    "dispatched_at": instant(9, 30),
                    "status": "success",
                    "latency_ms": 20,
                    "usage": {"prompt_tokens": 100, "completion_tokens": 0, "total_tokens": 100},
                }
            ],
        },
    )
    f04_clock.now = instant(8)  # App B request without pricing or latency.
    assert f04_alert_monitor.evaluate() == ()
    f04_clock.now = instant(10)  # App A cancelled request without complete cost.
    assert f04_alert_monitor.evaluate() == ()
    f04_clock.now = instant(12)
    assert f04_alert_monitor.evaluate() == ()


def test_overlapping_evaluations_emit_only_once(f04_alert_monitor, f04_clock, f04_admin):
    configure(f04_alert_monitor, "p95_latency_ms", "1")
    f04_clock.now = instant(9)
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: f04_alert_monitor.evaluate(), range(8)))
    assert sum(map(len, results)) == 1
    assert len(f04_alert_monitor.list_alerts(f04_admin)) == 1


def test_window_uses_config_at_start_and_keeps_alert_snapshots(f04_alert_monitor, f04_clock, f04_admin, f04_store):
    from src.services.observability import ingest_trace

    for hour in (10, 11):
        ingest_trace(
            f04_store,
            {
                "id": f"req_hour_{hour}",
                "application_id": "app_001",
                "created_at": instant(hour, 20),
                "status": "success",
                "latency_ms": 100,
            },
        )
    rule = configure(f04_alert_monitor, "p95_latency_ms", "1000")
    f04_clock.now = instant(8, 30)
    changed = f04_alert_monitor.update(rule.id, AlertThresholdPatch(threshold=Decimal("5")))
    assert changed.version == 2
    f04_clock.now = instant(9)
    (old,) = f04_alert_monitor.evaluate()
    assert old.threshold_version == 1 and old.threshold == Decimal("1000")
    (new_threshold,) = f04_alert_monitor.list_thresholds()
    assert new_threshold.threshold == Decimal("5")
    f04_clock.now = instant(10, 30)
    disabled = f04_alert_monitor.update(rule.id, AlertThresholdPatch(enabled=False))
    assert disabled.version == 3 and not disabled.enabled
    f04_clock.now = instant(11)
    (new,) = f04_alert_monitor.evaluate()
    assert new.threshold_version == 2 and new.threshold == Decimal("5")
    f04_clock.now = instant(12)
    assert f04_alert_monitor.evaluate() == ()
    assert f04_alert_monitor.list_alerts(f04_admin) == (new, old)
