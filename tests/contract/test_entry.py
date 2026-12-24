"""Đường vào `/v1/chat/completions`: xác thực, schema, hạn mức và thứ tự kiểm tra (FR-013-01, 02, 03)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from tests.contract.conftest import RATE_LIMIT, App, Harness, wait_for

CHAT = "/v1/chat/completions"
BAD_KEY = {"Authorization": "Bearer not-a-gateway-key"}
USER = {"role": "user", "content": "Hello"}
VALID: dict[str, Any] = {"model": "auto", "messages": [USER]}
INVALID = {"model": "auto"}
CALL = {"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}
TOOL = {"type": "function", "function": {"name": "lookup"}}

ERROR_TYPES = {429: "rate_limit_error", 503: "server_error"}


@pytest.fixture(scope="module")
def app(running_gateway: Harness) -> App:
    """Dùng chung cho các ca bị từ chối trước khi trừ hạn mức."""
    return running_gateway.app()


@pytest.fixture(autouse=True)
def answered_without_python(request: pytest.FixtureRequest, gateway: Harness) -> Iterator[None]:
    """Gateway Go phải tự trả lời mọi request bị từ chối ở đường vào, không nhờ Python."""
    before = gateway.forwarded()
    yield
    if request.node.get_closest_marker("routed") is None:
        assert gateway.forwarded() == before


def post(gateway: Harness, headers: dict[str, str], body: Any = None, *, content: bytes | None = None) -> httpx.Response:
    if content is not None:
        return gateway.http.post(CHAT, headers={"content-type": "application/json"} | headers, content=content)
    return gateway.http.post(CHAT, headers=headers, json=body)


def assert_error(
    response: httpx.Response, status: int, code: str, message: str | None = None, **extra: Any,
) -> dict[str, Any]:
    """So nguyên phong bì lỗi, để trường thừa hoặc thiếu cũng bị phát hiện."""
    assert response.status_code == status, response.text
    assert response.headers["x-request-id"].startswith("req_")
    assert response.headers["content-type"] == "application/json"
    assert response.headers["x-content-type-options"] == "nosniff"
    body = response.json()
    assert set(body) == {"error"}
    error = body["error"]
    assert error == {
        "message": message if message is not None else error["message"],
        "type": ERROR_TYPES.get(status, "invalid_request_error"), "code": code, **extra,
    }
    return error


def assert_unauthorized(response: httpx.Response) -> None:
    assert_error(response, 401, "UNAUTHORIZED", "Authentication required or invalid credentials")


def assert_invalid_schema(response: httpx.Response) -> None:
    assert_error(response, 422, "SCHEMA_VALIDATION_ERROR", "Request schema is invalid")


def exhaust(gateway: Harness, app: App) -> None:
    """Dùng hết hạn mức bằng request bị từ chối ngay sau khi trừ hạn mức, nên không gọi model."""
    for _ in range(RATE_LIMIT):
        assert post(gateway, app.headers, VALID | {"stream": True}).status_code == 400


class TestKey:
    @pytest.mark.parametrize("headers", [
        {}, BAD_KEY, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"},
    ])
    def test_missing_or_wrong_key(self, gateway: Harness, headers: dict[str, str]) -> None:
        assert_unauthorized(post(gateway, headers, VALID))

    def test_key_without_scheme(self, gateway: Harness, app: App) -> None:
        assert_unauthorized(post(gateway, {"Authorization": app.key}, VALID))

    def test_scheme_is_case_insensitive(self, gateway: Harness, app: App) -> None:
        assert_invalid_schema(post(gateway, {"Authorization": f"bearer {app.key}"}, INVALID))

    @pytest.mark.routed
    def test_revoked_key_stops_working_at_once(self, gateway: Harness) -> None:
        app = gateway.app("gpt-5.6-luna")
        assert gateway.chat(app).status_code == 200

        gateway.manage("DELETE", f"/keys/{app.key_id}")

        assert_unauthorized(gateway.chat(app))

    def test_expired_key(self, gateway: Harness, app: App) -> None:
        expires = datetime.now(UTC) + timedelta(seconds=2)
        key = gateway.manage("POST", f"/applications/{app.id}/keys", {"name": "short", "expires_at": expires.isoformat()})
        headers = {"Authorization": f"Bearer {key['key']}"}
        assert_invalid_schema(post(gateway, headers, INVALID))

        # Hạn tính theo đồng hồ PostgreSQL, có thể lệch vài trăm mili giây so với máy chạy test.
        wait_for(lambda: post(gateway, headers, INVALID).status_code == 401, "Key never expired")
        assert_unauthorized(post(gateway, headers, INVALID))

    def test_disabled_application(self, gateway: Harness) -> None:
        app = gateway.app()
        gateway.manage("PATCH", f"/applications/{app.id}", {"status": "disabled"})

        assert_error(gateway.chat(app), 403, "FORBIDDEN", "Operation not permitted")


class TestSchema:
    @pytest.mark.parametrize("change", [
        {"messages": []}, {"messages": "Hello"}, {"messages": ["Hello"]}, {"messages": None},
        {"model": ""}, {"model": "m" * 129}, {"model": None}, {"model": 1},
        {"temperature": -0.1}, {"temperature": 2.1}, {"temperature": "0.5"}, {"temperature": True},
        {"max_tokens": 0}, {"max_tokens": 1.0}, {"max_tokens": "10"}, {"max_completion_tokens": -1},
        {"stream": "true"}, {"stream": None}, {"stream": 1},
        {"n": 1}, {"user": "someone"}, {"top_p": 1},
        {"parallel_tool_calls": 1}, {"tool_choice": "any"}, {"tools": [{"type": "function"}]},
        {"tools": [TOOL] * 129}, {"tools": [{"type": "function", "function": {"name": "có dấu"}}]},
        {"response_format": {"type": "json_schema"}}, {"response_format": {"type": "xml"}},
        {"response_format": {"type": "text", "json_schema": {"name": "x"}}},
        {"function_call": "required"}, {"functions": "lookup"},
    ], ids=str)
    def test_invalid_field(self, gateway: Harness, app: App, change: dict[str, Any]) -> None:
        assert_invalid_schema(post(gateway, app.headers, VALID | change))

    @pytest.mark.parametrize("message", [
        {"role": "user"}, {"role": "user", "content": None}, {"role": "user", "content": 1},
        {"role": "developer", "content": "x"}, {"content": "x"}, USER | {"extra": 1},
        USER | {"tool_calls": [CALL]}, USER | {"function_call": {"name": "x"}}, USER | {"tool_call_id": "call_1"},
        {"role": "tool", "content": "x"}, {"role": "tool", "content": "x", "tool_call_id": ""},
        {"role": "tool", "content": "x", "tool_call_id": "có dấu"},
        {"role": "assistant", "content": None}, {"role": "assistant", "content": None, "tool_calls": []},
        {"role": "assistant", "tool_calls": [CALL | {"type": "other"}]},
        {"role": "assistant", "tool_calls": [CALL | {"function": {"name": "lookup", "arguments": {}}}]},
    ], ids=str)
    def test_invalid_message(self, gateway: Harness, app: App, message: dict[str, Any]) -> None:
        assert_invalid_schema(post(gateway, app.headers, VALID | {"messages": [message]}))

    @pytest.mark.parametrize("missing", ["model", "messages"])
    def test_missing_field(self, gateway: Harness, app: App, missing: str) -> None:
        body = {name: value for name, value in VALID.items() if name != missing}
        assert_invalid_schema(post(gateway, app.headers, body))

    @pytest.mark.parametrize("content", [b"", b"{", b"[]", b"null", b'"text"', b"\xff\xfe"])
    def test_body_is_not_a_json_object(self, gateway: Harness, app: App, content: bytes) -> None:
        assert_invalid_schema(post(gateway, app.headers, content=content))

    @pytest.mark.parametrize("change", [
        {"temperature": None}, {"temperature": 2}, {"max_tokens": None}, {"model": "m" * 128},
        {"tools": None}, {"tools": []}, {"tool_choice": "auto"}, {"functions": None, "function_call": None},
        {"messages": [USER | {"name": None, "tool_calls": None, "function_call": None, "tool_call_id": None}]},
        {"messages": [USER | {"tool_calls": []}]},
    ], ids=str)
    def test_accepted_by_the_schema(self, gateway: Harness, change: dict[str, Any]) -> None:
        """`stream` đứng ngay sau schema và hạn mức, nên lỗi này chứng minh schema đã cho qua."""
        app = gateway.app()
        response = post(gateway, app.headers, VALID | change | {"stream": True})
        assert_error(response, 400, "STREAM_NOT_SUPPORTED", "Streaming is not supported")


class TestUnsupported:
    @pytest.mark.parametrize(("change", "param"), [
        ({"functions": []}, "functions"),
        ({"function_call": "auto"}, "function_call"),
        ({"functions": [{}], "function_call": "none"}, "functions"),
        ({"messages": [USER, {"role": "function", "content": "x", "name": "f"}]}, "messages[1].role"),
        ({"messages": [{"role": "assistant", "function_call": {"name": "f"}, "name": "x"}, USER]},
         "messages[0].function_call"),
        ({"messages": [{"role": "user", "content": [{"type": "text", "text": "x"}], "name": "Lan"}]}, "messages[0].name"),
        ({"messages": [USER, {"role": "user", "content": []}]}, "messages[1].content"),
        ({"messages": [{"role": "function", "content": "x"}], "function_call": "auto"}, "function_call"),
    ], ids=lambda value: value if isinstance(value, str) else "")
    def test_parameter(self, gateway: Harness, change: dict[str, Any], param: str) -> None:
        response = post(gateway, gateway.app().headers, VALID | change)
        assert_error(response, 400, "UNSUPPORTED_PARAMETER", f"'{param}' is not supported by this gateway", param=param)


class TestToolRules:
    ASKS = {"role": "assistant", "content": None, "tool_calls": [CALL]}
    ANSWER = {"role": "tool", "tool_call_id": "call_1", "content": "ok"}

    @pytest.mark.parametrize(("change", "message"), [
        ({"tools": [TOOL, TOOL]}, "Tool names must be unique"),
        ({"tools": [TOOL], "tool_choice": {"type": "function", "function": {"name": "other"}}},
         "tool_choice names a function that is not in tools"),
        ({"tool_choice": "required"}, "tool_choice 'required' needs at least one tool"),
        ({"messages": [USER, ANSWER]}, "messages[1] does not answer a tool call of the preceding assistant message"),
        ({"messages": [USER, ASKS, USER]}, "messages[2] comes before every preceding tool call has a tool message"),
        ({"messages": [USER, ASKS | {"tool_calls": [CALL, CALL]}]}, "messages[1] repeats a tool call id"),
        ({"messages": [USER, ASKS]}, "Every tool call needs a tool message with its result"),
    ], ids=lambda value: value if isinstance(value, str) else "")
    def test_rule(self, gateway: Harness, change: dict[str, Any], message: str) -> None:
        assert_error(post(gateway, gateway.app().headers, VALID | change), 400, "VALIDATION_ERROR", message)


class TestRateLimit:
    def test_limit_is_shared_by_every_key_of_the_application(self, gateway: Harness) -> None:
        app = gateway.app()
        other = gateway.manage("POST", f"/applications/{app.id}/keys", {"name": "second"})
        exhaust(gateway, app)

        for headers in (app.headers, {"Authorization": f"Bearer {other['key']}"}):
            response = post(gateway, headers, VALID | {"stream": True})
            assert_error(response, 429, "RATE_LIMIT_EXCEEDED", "Too many requests for this application; retry later")
            assert 1 <= int(response.headers["retry-after"]) <= 60
        assert gateway.upstream.calls == []

    @pytest.mark.routed
    def test_refused_and_served_requests_share_the_limit(self, gateway: Harness) -> None:
        """Request bị từ chối và request được phục vụ có thể do hai Gateway khác nhau trả lời."""
        app = gateway.app("gpt-5.6-luna")
        for _ in range(RATE_LIMIT - 2):
            assert post(gateway, app.headers, VALID | {"stream": True}).status_code == 400
        assert [gateway.chat(app).status_code for _ in range(3)] == [200, 200, 429]

        assert_error(post(gateway, app.headers, VALID | {"stream": True}), 429, "RATE_LIMIT_EXCEEDED")

    @pytest.mark.routed
    def test_other_applications_and_model_list_are_not_affected(self, gateway: Harness) -> None:
        app, neighbour = gateway.app(), gateway.app("gpt-5.6-luna")
        exhaust(gateway, app)

        assert gateway.chat(neighbour).status_code == 200
        assert gateway.http.get("/v1/models", headers=app.headers).status_code == 200


class TestOrder:
    """Mỗi ca vi phạm hai điều kiện liền kề trong FR-013-02; lỗi trả về phải là điều kiện đứng trước."""

    def test_broken_json_before_key(self, gateway: Harness) -> None:
        assert_invalid_schema(post(gateway, BAD_KEY, content=b"{"))

    def test_key_before_schema(self, gateway: Harness) -> None:
        assert_unauthorized(post(gateway, BAD_KEY, INVALID))

    def test_disabled_application_before_schema(self, gateway: Harness) -> None:
        app = gateway.app()
        gateway.manage("PATCH", f"/applications/{app.id}", {"status": "disabled"})
        assert_error(post(gateway, app.headers, INVALID), 403, "FORBIDDEN")

    def test_schema_before_rate_limit(self, gateway: Harness) -> None:
        app = gateway.app()
        exhaust(gateway, app)
        assert_invalid_schema(post(gateway, app.headers, INVALID))

    def test_schema_errors_do_not_use_the_limit(self, gateway: Harness) -> None:
        app = gateway.app()
        for _ in range(3):
            assert_invalid_schema(post(gateway, app.headers, INVALID))
        exhaust(gateway, app)

    def test_rate_limit_before_stream(self, gateway: Harness) -> None:
        app = gateway.app()
        exhaust(gateway, app)
        assert_error(post(gateway, app.headers, VALID | {"stream": True}), 429, "RATE_LIMIT_EXCEEDED")

    def test_stream_before_unsupported_parameter(self, gateway: Harness) -> None:
        body = VALID | {"stream": True, "functions": []}
        assert_error(post(gateway, gateway.app().headers, body), 400, "STREAM_NOT_SUPPORTED")

    def test_unsupported_parameter_before_tool_rules(self, gateway: Harness) -> None:
        body = VALID | {"functions": [], "tools": [TOOL, TOOL]}
        assert_error(post(gateway, gateway.app().headers, body), 400, "UNSUPPORTED_PARAMETER", param="functions")

    def test_tool_rules_before_empty_prompt(self, gateway: Harness) -> None:
        body = {"model": "auto", "messages": [{"role": "user", "content": " "}], "tools": [TOOL, TOOL]}
        assert_error(post(gateway, gateway.app().headers, body), 400, "VALIDATION_ERROR", "Tool names must be unique")

    def test_empty_prompt_before_routing(self, gateway: Harness) -> None:
        body = {"model": "not-allowed", "messages": [{"role": "user", "content": " \n"}]}
        response = post(gateway, gateway.app().headers, body)
        assert_error(response, 400, "VALIDATION_ERROR", "At least one non-empty user message is required")

    @pytest.mark.routed
    def test_input_size_before_model_permission(self, gateway: Harness) -> None:
        app = gateway.app(policy={"constraints": {"max_input_tokens": 128}})
        error = assert_error(gateway.chat(app, "a" * 33, model="not-allowed"), 400, "INPUT_TOO_LARGE")
        # 64 cho phong bì, 32 cho message, 33 byte nội dung.
        assert "129 bytes" in error["message"]
        assert "limit of 128 bytes" in error["message"]
        assert_error(gateway.chat(app, "a" * 32, model="not-allowed"), 403, "FORBIDDEN",
                     "Model is not allowed for this application")
