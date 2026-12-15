import json
import os
import secrets
from pathlib import Path

import httpx

from src.services.postgres_applications import PostgresApplicationStore

app_id = json.loads(Path("/out/session").read_text())[0]
store = PostgresApplicationStore(os.environ["DATABASE_URL"])
email = secrets.token_hex(5) + "@example.test"
password = secrets.token_hex(24)
store.add_user(email, password, "platform_admin")
client = httpx.Client(
    base_url=("http://backend:8000" if os.environ["ROUTER_URL"].endswith("8091") else "http://nginx") + "/api/v1/",
    timeout=30,
)


def post(path, data):
    response = client.post(path, json=data)
    if response.is_error:
        print(path, response.status_code, "" if path.startswith("admin/") else "")
        raise SystemExit(1)
    return response.json()


client.headers["Authorization"] = "Bearer " + post("auth/login", dict(email=email, password=password))["access_token"]
Path("/out/readsession").write_text(client.headers["Authorization"])
for kind, options in [
    ("routing", dict(scope="shared", smart_routing={})),
    ("guardrail", dict(prompt_injection=dict(enabled=True, action="block"))),
]:
    path = "admin/" + kind + "-policies"
    if kind == "routing" and os.environ.get("CACHE_TEST") == "yes":
        options["response_cache"] = dict(enabled=True, ttl_seconds=300, data_classification="synthetic")
    draft = post(path, dict(name="Zero " + kind + secrets.token_hex(3), **options))
    post(
        path + "/" + draft["id"] + "/deploy",
        dict(
            version=draft["version"], application_ids=[app_id], confirm=True, reason="Isolated zero cost benchmark only"
        ),
    )
    print(kind, draft["version"])
