"""Kiểm tra chính môi trường thử: request đi trọn vòng và không gì ra khỏi máy."""

import subprocess
import sys

import httpx
import pytest

from tests.contract.conftest import ROOT, Harness, model_id
from tests.contract.mock_upstream import ROUTER_PATH
from tests.contract.python_gateway import EGRESS_MARKER, is_local


@pytest.mark.usefixtures("answered_without_python")
def test_request_goes_through_real_gateway(gateway: Harness) -> None:
    app = gateway.app("gpt-5.6-luna", "gemini-3.1-flash-lite")

    response = gateway.chat(app, "What is 2 + 2?")

    assert response.status_code == 200, response.text
    assert response.json()["model"] == model_id("gpt-5.6-luna")
    assert [call.vendor for call in gateway.upstream.calls] == ["openai"]
    assert gateway.trace(response)["status"] == "success"


def test_mock_router_wants_the_internal_token(gateway: Harness) -> None:
    router = f"{gateway.upstream.url}{ROUTER_PATH}"

    assert httpx.get(f"{router}/health").status_code == 200
    assert httpx.get(f"{router}/models").status_code == 401
    assert httpx.post(f"{router}/route", json={"candidates": []}).status_code == 401
    assert gateway.upstream.router.rejected == ["/models", "/route"]


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "::1", b"127.0.0.1", None])
def test_local_hosts_are_allowed(host: object) -> None:
    assert is_local(host)


@pytest.mark.parametrize("connect", [
    "socket.create_connection(('api.openai.com', 443), 2)",
    "socket.create_connection(('192.0.2.1', 443), 2)",
    "asyncio.Runner(loop_factory=asyncio.SelectorEventLoop).run(asyncio.open_connection('192.0.2.1', 443))",
])
def test_leaving_the_machine_is_blocked(connect: str) -> None:
    code = f"import asyncio, socket; from tests.contract.python_gateway import block_egress; block_egress(); {connect}"

    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=30)

    assert result.returncode != 0
    assert "EgressBlockedError" in result.stderr
    assert EGRESS_MARKER in result.stderr
