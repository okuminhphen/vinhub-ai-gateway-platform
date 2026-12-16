from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.core.db import open_postgres
from src.models.observability import AlertThresholdConfig, RequestTrace
from src.observability.adapters.postgres_store import PostgresAlertMonitor, PostgresTraceStore, PostgresVersionedPricing
from src.observability.alert_delivery import Outcome, deliver_pending
from tests.postgres.test_f03_catalog import f03_client  # noqa: F401


def test_closed_window_creates_one_delivery_per_channel_and_respects_missing_cost(
    f03_client, postgres_url, monkeypatch,  # noqa: F811
):
    client, admin, _, models, app_id = f03_client
    monkeypatch.setenv("F04_ALERT_SLACK_DESTINATIONS", '{"team":"stub"}')
    monkeypatch.setenv("F04_ALERT_EMAIL_DESTINATIONS", '{"oncall":"stub"}')
    app_path = f"/api/v1/admin/applications/{app_id}"
    for channel, ref in (("slack", "team"), ("email", "oncall")):
        response = client.patch(f"{app_path}/alert-destinations", headers=admin,
                                json={"channel": channel, "destination_ref": ref, "enabled": True})
        assert response.status_code == 200, response.text
    assert "stub" not in client.get(f"{app_path}/alert-destinations", headers=admin).text
    hour = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    clock = [hour - timedelta(hours=3)]
    traces = PostgresTraceStore(postgres_url)
    monitor = PostgresAlertMonitor(postgres_url, traces, PostgresVersionedPricing(postgres_url, use_recorded_cost=True),
                                   clock=lambda: clock[0], late_grace_minutes=0)
    monitor.create(AlertThresholdConfig(metric="total_cost_usd", threshold=Decimal("0.01"),
                                        application_id=app_id, window_hours=1))
    for idx, (offset, cost) in enumerate([(-2, "0.20"), (-2, None), (-1, "0.20")]):
        created = hour + timedelta(hours=offset, minutes=5)
        traces.save(RequestTrace(id=f"req_alert_{idx}", application_id=app_id, created_at=created,
                                 status="success", estimated_cost_usd=cost, attempts=[{
                                     "model_id": models[0]["id"], "dispatched_at": created, "attempt_number": 1,
                                     "status": "success", "estimated_cost_usd": cost,
                                     "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
                                     if cost is not None else None,
                                 }]))
        with open_postgres(postgres_url) as conn:
            conn.execute("UPDATE requests SET recorded_at = %s WHERE id = %s", (created, f"req_alert_{idx}"))
    clock[0] = hour + timedelta(minutes=5)
    def enqueue_then_crash(conn, alert):
        from src.observability.alert_delivery import enqueue_alert
        enqueue_alert(conn, alert)
        raise RuntimeError("simulated crash before commit")

    with monkeypatch.context() as patch:
        patch.setattr("src.observability.adapters.postgres_store.enqueue_alert", enqueue_then_crash)
        with pytest.raises(RuntimeError, match="simulated crash"):
            monitor.evaluate()
    with open_postgres(postgres_url) as conn:
        assert conn.execute("SELECT count(*) AS n FROM alerts").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM f04_alert_deliveries").fetchone()["n"] == 0
    alerts = monitor.evaluate()
    assert len(alerts) == 1 and alerts[0].window_start == hour - timedelta(hours=1)
    assert monitor.evaluate() == ()
    states = client.get(f"{app_path}/alert-deliveries", headers=admin).json()["items"]
    assert {item["channel"] for item in states} == {"email", "slack"}
    sent = []

    def slack(_dest, message):
        sent.append(message)
        return Outcome("retry_wait", "RATE_LIMITED", 120)

    assert deliver_pending(postgres_url, adapters={
        "slack": slack, "email": lambda *_: Outcome("ambiguous", "DELIVERY_UNCONFIRMED"),
    }) == 2
    assert deliver_pending(postgres_url, adapters={}) == 0
    assert app_id in sent[0] and "0.20" in sent[0] and "stub" not in sent[0]
    states = client.get(f"{app_path}/alert-deliveries", headers=admin).json()["items"]
    assert {item["status"] for item in states} == {"ambiguous", "retry_wait"}
    with open_postgres(postgres_url) as conn:
        row = conn.execute("""
            SELECT next_at - statement_timestamp() AS delay FROM f04_alert_deliveries WHERE channel = 'slack'
        """).fetchone()
        assert row["delay"].total_seconds() > 59


        conn.execute("""
            UPDATE f04_alert_deliveries SET status = 'sending', lease_owner = 'crashed',
                lease_until = statement_timestamp() - interval '1 second' WHERE channel = 'slack'
        """)
    assert deliver_pending(postgres_url, adapters={}) == 0
    with open_postgres(postgres_url) as conn:
        state = conn.execute("SELECT status, error_code FROM f04_alert_deliveries WHERE channel = 'slack'").fetchone()
        assert state == {"status": "ambiguous", "error_code": "LEASE_EXPIRED"}
