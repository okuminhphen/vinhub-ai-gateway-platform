def _first_app(client, headers):
    return client.get("/api/v1/applications", headers=headers).json()[0]


def test_list_is_scoped_by_role(client, admin, eng_a, eng_b):
    assert [a["name"] for a in client.get("/api/v1/applications", headers=eng_a).json()] == ["IT Helpdesk"]
    assert [a["name"] for a in client.get("/api/v1/applications", headers=eng_b).json()] == ["HR Assistant"]
    assert len(client.get("/api/v1/applications", headers=admin).json()) == 2


def test_requires_authentication(client):
    assert client.get("/api/v1/applications").status_code == 401
    assert client.post("/api/v1/applications", json={"name": "x"}).status_code == 401


def test_create_app_201_and_creator_can_see_it(client, eng_a):
    r = client.post("/api/v1/applications", headers=eng_a, json={"name": "Sales Bot", "description": "d"})
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "active" and body["name"] == "Sales Bot" and body["id"].startswith("app_")
    assert client.get(f"/api/v1/applications/{body['id']}", headers=eng_a).status_code == 200


def test_duplicate_name_same_owner_is_409(client, eng_a):
    r = client.post("/api/v1/applications", headers=eng_a, json={"name": "it helpdesk"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONFLICT"


def test_invalid_body_is_422(client, eng_a):
    assert client.post("/api/v1/applications", headers=eng_a, json={"name": ""}).status_code == 422
    assert client.post("/api/v1/applications", headers=eng_a, json={}).status_code == 422


def test_engineer_cannot_read_or_patch_other_app_even_with_id(client, eng_a, eng_b):
    app_b = _first_app(client, eng_b)
    r = client.get(f"/api/v1/applications/{app_b['id']}", headers=eng_a)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert client.patch(f"/api/v1/applications/{app_b['id']}", headers=eng_a, json={"name": "hack"}).status_code == 404
    assert _first_app(client, eng_b)["name"] == "HR Assistant"


def test_unknown_id_is_404_same_as_forbidden(client, eng_a):
    assert client.get("/api/v1/applications/app_nope", headers=eng_a).status_code == 404


def test_owner_can_update_name_and_status(client, eng_a):
    app = _first_app(client, eng_a)
    r = client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"name": "IT Desk", "status": "disabled"})
    assert r.status_code == 200 and r.json()["name"] == "IT Desk" and r.json()["status"] == "disabled"
    assert client.patch(f"/api/v1/applications/{app['id']}", headers=eng_a, json={"status": "bogus"}).status_code == 422


def test_admin_manages_any_app(client, admin, eng_b):
    app_b = _first_app(client, eng_b)
    assert client.get(f"/api/v1/applications/{app_b['id']}", headers=admin).status_code == 200
    r = client.patch(f"/api/v1/applications/{app_b['id']}", headers=admin, json={"status": "disabled"})
    assert r.status_code == 200 and r.json()["status"] == "disabled"
