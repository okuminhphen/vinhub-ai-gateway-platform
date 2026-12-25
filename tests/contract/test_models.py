"""`GET /v1/models` (Contracts 3.2)."""

import time

from tests.contract.conftest import Harness, model_id
from tests.contract.test_entry import BAD_KEY, assert_error, assert_unauthorized


def listed(gateway: Harness, headers: dict[str, str]) -> list[str]:
    response = gateway.http.get("/v1/models", headers=headers)
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["data"]]


def test_lists_only_models_the_application_may_use(gateway: Harness) -> None:
    app = gateway.app("gpt-5.6-luna", "gemini-3.1-flash-lite")

    response = gateway.http.get("/v1/models", headers=app.headers)

    assert response.status_code == 200, response.text
    assert response.headers["x-request-id"].startswith("req_")
    body = response.json()
    assert set(body) == {"object", "data"}
    assert body["object"] == "list"
    assert [row["id"] for row in body["data"]][0] == "auto"
    assert {row["id"] for row in body["data"]} == {"auto", model_id("gpt-5.6-luna"), model_id("gemini-3.1-flash-lite")}
    for row in body["data"]:
        assert set(row) == {"id", "object", "created", "owned_by"}
        assert (row["object"], row["owned_by"]) == ("model", "gateway")
        assert abs(row["created"] - time.time()) < 60


def test_application_without_egress_only_has_auto(gateway: Harness) -> None:
    assert listed(gateway, gateway.app("gpt-5.6-luna", egress=False).headers) == ["auto"]


def test_new_policy_takes_effect_on_the_next_request(gateway: Harness) -> None:
    app = gateway.app("gpt-5.6-luna")
    assert listed(gateway, app.headers) == ["auto", model_id("gpt-5.6-luna")]

    gateway.change_policy(app, "qwen-flash")

    assert listed(gateway, app.headers) == ["auto", model_id("qwen-flash")]


def test_rejects_unknown_key_and_disabled_application(gateway: Harness) -> None:
    assert_unauthorized(gateway.http.get("/v1/models", headers=BAD_KEY))
    app = gateway.app()
    gateway.manage("PATCH", f"/applications/{app.id}", {"status": "disabled"})
    assert_error(gateway.http.get("/v1/models", headers=app.headers), 403, "FORBIDDEN", "Operation not permitted")
