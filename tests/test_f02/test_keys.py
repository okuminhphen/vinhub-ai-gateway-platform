import logging


def _app(client, headers):
    return client.get("/api/v1/applications", headers=headers).json()[0]


def _make_key(client, headers, app_id, name="Development Key"):
    r = client.post(f"/api/v1/applications/{app_id}/keys", headers=headers, json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()


def test_create_key_shows_plaintext_once_with_prefix(client, eng_a):
    app = _app(client, eng_a)
    body = _make_key(client, eng_a, app["id"])
    assert body["key"].startswith("gw_") and body["prefix"] == body["key"][:7] and body["id"].startswith("key_")


def test_list_keys_has_no_secret_fields(client, eng_a):
    app = _app(client, eng_a)
    created = _make_key(client, eng_a, app["id"])
    r = client.get(f"/api/v1/applications/{app['id']}/keys", headers=eng_a)
    assert r.status_code == 200
    item = r.json()[0]
    assert set(item) == {"id", "name", "prefix", "created_at", "revoked_at"}
    assert created["key"] not in r.text and item["revoked_at"] is None
    assert created["key"] not in client.get(f"/api/v1/applications/{app['id']}", headers=eng_a).text


def test_key_not_written_to_logs(client, eng_a, caplog):
    app = _app(client, eng_a)
    with caplog.at_level(logging.DEBUG):
        created = _make_key(client, eng_a, app["id"])
        client.get(f"/api/v1/applications/{app['id']}/keys", headers=eng_a)
    assert created["key"] not in caplog.text


def test_other_engineer_cannot_create_or_list_keys(client, eng_a, eng_b):
    app_b = _app(client, eng_b)
    assert client.post(f"/api/v1/applications/{app_b['id']}/keys", headers=eng_a, json={"name": "x"}).status_code == 404
    assert client.get(f"/api/v1/applications/{app_b['id']}/keys", headers=eng_a).status_code == 404
    assert client.get(f"/api/v1/applications/{app_b['id']}/keys", headers=eng_b).json() == []


def test_key_endpoints_require_auth_and_valid_body(client, eng_a):
    app = _app(client, eng_a)
    assert client.post(f"/api/v1/applications/{app['id']}/keys", json={"name": "x"}).status_code == 401
    assert client.post(f"/api/v1/applications/{app['id']}/keys", headers=eng_a, json={}).status_code == 422
