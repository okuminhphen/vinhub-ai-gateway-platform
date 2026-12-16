import pytest
from fastapi.testclient import TestClient

from src.applications.deps import reset_store
from src.applications.service import seed_store
from src.main import app


@pytest.fixture
def client():
    reset_store(seed_store())
    yield TestClient(app)
    reset_store(None)


def login(client, email, password):
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def admin(client):
    return login(client, "admin@example.test", "admin-pass-123")


@pytest.fixture
def eng_a(client):
    return login(client, "engineer.a@example.test", "engineer-a-pass")


@pytest.fixture
def eng_b(client):
    return login(client, "engineer.b@example.test", "engineer-b-pass")
