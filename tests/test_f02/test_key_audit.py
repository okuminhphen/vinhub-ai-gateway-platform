"""F02 — hạn dùng Gateway key và nhật ký audit thao tác quản trị."""

import logging
from datetime import UTC, datetime, timedelta

from src.applications.audit import audit_event
from src.applications.deps import get_store
from tests.test_f02.test_keys import ProviderSpy, _app, _make_key

AUDIT = "/api/v1/admin/audit-events"


def _future(**delta) -> str:
    return (datetime.now(UTC) + timedelta(**(delta or {"days": 30}))).isoformat()


# ---- Hạn dùng Gateway key ----


def test_key_with_expiry_is_listed_and_rejected_by_gateway_once_expired(client, eng_a):
    app = _app(client, eng_a)
    created = client.post(f"/api/v1/applications/{app['id']}/keys", headers=eng_a,
                          json={"name": "Short lived", "expires_at": _future(days=7)})
    assert created.status_code == 201
    body = created.json()
    assert body["expires_at"] is not None
    listed = client.get(f"/api/v1/applications/{app['id']}/keys", headers=eng_a).json()
    assert listed[0]["expires_at"] == body["expires_at"]

    spy = ProviderSpy()
    assert spy.gateway_request(get_store(), body["key"]) is not None
    store = get_store()
    store.keys[body["id"]] = store.keys[body["id"]].model_copy(
        update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)})
    assert spy.gateway_request(get_store(), body["key"]) is None and spy.calls == 1

    gateway = {"Authorization": f"Bearer {body['key']}"}
    assert client.get("/v1/models", headers=gateway).status_code == 401
    completion = client.post("/v1/chat/completions", headers=gateway,
                             json={"model": "auto", "messages": [{"role": "user", "content": "hi"}]})
    assert completion.status_code == 401 and completion.json()["error"]["code"] == "UNAUTHORIZED"


def test_key_expiry_must_be_future_and_timezone_aware(client, eng_a):
    app = _app(client, eng_a)
    path = f"/api/v1/applications/{app['id']}/keys"
    past = client.post(path, headers=eng_a, json={"name": "x", "expires_at": _future(minutes=-1)})
    naive = client.post(path, headers=eng_a, json={"name": "x", "expires_at": "2030-01-01T00:00:00"})
    assert past.status_code == 400 and past.json()["error"]["code"] == "VALIDATION_ERROR"
    assert naive.status_code == 422
    assert _make_key(client, eng_a, app["id"])["expires_at"] is None


# ---- Audit ----


def _run_admin_actions(client, eng_a):
    app = client.post("/api/v1/applications", headers=eng_a, json={"name": "Audited app"}).json()
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"name": "Audited app v2"})
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "disabled"})
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "active"})
    key = _make_key(client, eng_a, app["id"], name="Audited key")
    assert client.delete(f"/api/v1/keys/{key['id']}", headers=eng_a).status_code == 204
    assert client.delete(f"/api/v1/keys/{key['id']}", headers=eng_a).status_code == 204  # lần hai không ghi thêm
    return app, key


def test_admin_reads_who_did_what_on_which_object(client, eng_a, admin):
    app, key = _run_admin_actions(client, eng_a)
    reply = client.get(AUDIT, headers=admin)

    assert reply.status_code == 200
    events = [e for e in reply.json()["items"] if e["application_id"] == app["id"]]
    assert [e["action"] for e in reversed(events)] == [
        "application.create", "application.update", "application.disable", "application.enable",
        "api_key.create", "api_key.revoke",
    ]
    assert {e["actor_label"] for e in events} == {"engineer.a@example.test"}
    assert all(e["actor_id"] and e["occurred_at"] for e in events)
    assert events[0]["target_type"] == "api_key" and events[0]["target_id"] == key["id"]
    assert events[-2]["details"] == {"fields": ["name"]}


def test_engineer_and_anonymous_cannot_read_audit(client, eng_a):
    _run_admin_actions(client, eng_a)
    forbidden = client.get(AUDIT, headers=eng_a)
    assert forbidden.status_code == 403 and forbidden.json()["error"]["code"] == "FORBIDDEN"
    assert client.get(AUDIT).status_code == 401


def test_audit_never_contains_raw_key_prefix_or_password(client, eng_a, admin, caplog):
    with caplog.at_level(logging.DEBUG):
        _, key = _run_admin_actions(client, eng_a)
        text = client.get(AUDIT, headers=admin).text
    assert key["key"] not in text and key["prefix"] not in text and key["key"] not in caplog.text
    assert "engineer-a-pass" not in text and "key_hash" not in text


def test_audit_pages_newest_first_with_cursor(client, eng_a, admin):
    _run_admin_actions(client, eng_a)
    first = client.get(AUDIT, headers=admin, params={"limit": 2}).json()
    second = client.get(AUDIT, headers=admin, params={"limit": 2, "cursor": first["next_cursor"]}).json()
    assert len(first["items"]) == 2 and first["next_cursor"]
    assert first["items"][0]["occurred_at"] >= first["items"][1]["occurred_at"] >= second["items"][0]["occurred_at"]
    assert not {e["id"] for e in first["items"]} & {e["id"] for e in second["items"]}
    assert client.get(AUDIT, headers=admin, params={"cursor": "not-a-cursor"}).status_code == 400


def test_cli_events_have_no_dashboard_actor():
    event = audit_event(None, "user.disable", "user", "usr_1")
    assert event.actor_id is None and event.actor_label == "cli:manage_user" and event.id.startswith("aud_")
