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
    assert set(item) == {"id", "name", "prefix", "created_at", "revoked_at", "expires_at"}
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


# ---- Thu hồi key và xác thực cho Gateway (provider spy) ----


class ProviderSpy:
    def __init__(self):
        self.calls = 0

    def gateway_request(self, store, raw_key):
        """Mô phỏng biên Gateway: xác thực key TRƯỚC khi gọi provider."""
        ctx = store.resolve_key(raw_key)
        if ctx is None:
            return None
        self.calls += 1
        return ctx


def _store():
    from src.applications.deps import get_store

    return get_store()


def test_valid_key_maps_to_its_app_without_secret(client, eng_a):
    app = _app(client, eng_a)
    created = _make_key(client, eng_a, app["id"])
    spy = ProviderSpy()
    ctx = spy.gateway_request(_store(), created["key"])
    assert ctx.application_id == app["id"] and ctx.key_id == created["id"] and ctx.source == "gateway_key"
    assert created["key"] not in ctx.model_dump_json() and spy.calls == 1


def test_revoke_204_then_gateway_rejects_with_zero_provider_calls(client, eng_a):
    app = _app(client, eng_a)
    created = _make_key(client, eng_a, app["id"])
    spy = ProviderSpy()
    assert spy.gateway_request(_store(), created["key"]) is not None
    assert client.delete(f"/api/v1/keys/{created['id']}", headers=eng_a).status_code == 204
    assert spy.gateway_request(_store(), created["key"]) is None and spy.calls == 1
    listed = client.get(f"/api/v1/applications/{app['id']}/keys", headers=eng_a).json()
    assert listed[0]["revoked_at"] is not None
    assert client.delete(f"/api/v1/keys/{created['id']}", headers=eng_a).status_code == 204  # idempotent


def test_wrong_or_unknown_key_rejected_zero_provider_calls(client, eng_a):
    spy = ProviderSpy()
    for bad in ["gw_not_a_real_key", "", "Bearer x"]:
        assert spy.gateway_request(_store(), bad) is None
    assert spy.calls == 0


def test_revoke_other_apps_key_is_404_and_key_stays_valid(client, eng_a, eng_b):
    app_b = _app(client, eng_b)
    created = _make_key(client, eng_b, app_b["id"])
    assert client.delete(f"/api/v1/keys/{created['id']}", headers=eng_a).status_code == 404
    assert client.delete("/api/v1/keys/key_unknown", headers=eng_a).status_code == 404
    spy = ProviderSpy()
    assert spy.gateway_request(_store(), created["key"]) is not None


def test_disabled_app_key_rejected_zero_provider_calls(client, eng_a):
    app = _app(client, eng_a)
    created = _make_key(client, eng_a, app["id"])
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "disabled"})
    spy = ProviderSpy()
    assert spy.gateway_request(_store(), created["key"]) is None and spy.calls == 0
    client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "active"})
    assert spy.gateway_request(_store(), created["key"]) is not None


def test_admin_can_revoke_any_key(client, admin, eng_b):
    created = _make_key(client, eng_b, _app(client, eng_b)["id"])
    assert client.delete(f"/api/v1/keys/{created['id']}", headers=admin).status_code == 204


# ---- Hướng dẫn tích hợp (F02-05) ----


def test_integration_guide_has_endpoint_and_sample_only(client, eng_a):
    app = _app(client, eng_a)
    created = _make_key(client, eng_a, app["id"])
    r = client.get(f"/api/v1/applications/{app['id']}/integration", headers=eng_a)
    assert r.status_code == 200
    body = r.json()
    assert body["gateway_endpoint"].endswith("/v1/chat/completions")
    assert "Authorization: Bearer" in body["sample_curl"] and '"model":"auto"' in body["sample_curl"]
    assert created["key"] not in r.text


def test_integration_guide_out_of_scope_404_and_requires_auth(client, eng_a, eng_b):
    app_b = _app(client, eng_b)
    assert client.get(f"/api/v1/applications/{app_b['id']}/integration", headers=eng_a).status_code == 404
    assert client.get(f"/api/v1/applications/{app_b['id']}/integration").status_code == 401


# ---- F02-05: URL công khai của Gateway trong mẫu tích hợp ----


def _public_base(monkeypatch, value):
    from src.core.config import get_settings

    monkeypatch.setattr(get_settings(), "gateway_public_base_url", value)


def test_integration_guide_uses_public_base_url_not_request_host(client, eng_a, monkeypatch):
    _public_base(monkeypatch, "https://gw.example.test")
    app = _app(client, eng_a)
    r = client.get(f"/api/v1/applications/{app['id']}/integration", headers={**eng_a, "Host": "10.1.2.3:8000"})
    assert r.status_code == 200
    body = r.json()
    assert body["gateway_endpoint"] == "https://gw.example.test/v1/chat/completions"
    assert body["models_endpoint"] == "https://gw.example.test/v1/models"
    assert "curl -X POST https://gw.example.test/v1/chat/completions" in body["sample_curl"]
    assert "10.1.2.3" not in r.text and "http://" not in r.text


def test_integration_guide_public_base_url_trailing_slash_has_no_double_slash(client, eng_a, monkeypatch):
    from src.core.config import Settings

    normalized = Settings(_env_file=None, gateway_public_base_url="https://gw.example.test/").gateway_public_base_url
    _public_base(monkeypatch, normalized)
    app = _app(client, eng_a)
    body = client.get(f"/api/v1/applications/{app['id']}/integration", headers=eng_a).json()
    assert body["gateway_endpoint"] == "https://gw.example.test/v1/chat/completions"
    assert "//v1" not in body["gateway_endpoint"] and "//v1" not in body["sample_curl"]


def test_integration_guide_without_public_base_url_uses_request_url(client, eng_a, monkeypatch):
    _public_base(monkeypatch, "")
    app = _app(client, eng_a)
    r = client.get(f"/api/v1/applications/{app['id']}/integration", headers={**eng_a, "Host": "10.1.2.3:8000"})
    body = r.json()
    assert body["gateway_endpoint"] == "http://10.1.2.3:8000/v1/chat/completions"
    assert body["models_endpoint"] == "http://10.1.2.3:8000/v1/models"


def test_integration_guide_with_public_base_url_keeps_scope_and_sample_key(client, eng_a, eng_b, monkeypatch):
    _public_base(monkeypatch, "https://gw.example.test")
    app_a = _app(client, eng_a)
    created = _make_key(client, eng_a, app_a["id"])
    r = client.get(f"/api/v1/applications/{app_a['id']}/integration", headers=eng_a)
    assert r.json()["sample_key"] == "gw_YOUR_GATEWAY_KEY" and created["key"] not in r.text
    app_b = _app(client, eng_b)
    assert client.get(f"/api/v1/applications/{app_b['id']}/integration", headers=eng_a).status_code == 404
    assert client.get(f"/api/v1/applications/{app_b['id']}/integration").status_code == 401
