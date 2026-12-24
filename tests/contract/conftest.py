"""Dựng một Gateway thật và dữ liệu thử cho kiểm thử hợp đồng.

Test chỉ nói chuyện với Gateway qua HTTP, nên cùng một bộ test dùng được cho mọi bản Gateway.
PostgreSQL và Redis là thật; hãng model và router IRT là `MockUpstream`.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Any

import httpx
import pytest
from redis import Redis

from src.db import migrate, open_postgres
from src.services.postgres_applications import PostgresApplicationStore
from tests.contract.mock_upstream import ROUTER_PATH, MockUpstream
from tests.contract.python_gateway import EGRESS_MARKER
from tests.fixtures.postgres import isolated_schema

ROOT = Path(__file__).resolve().parents[2]
ADMIN = ("contract-admin@example.test", secrets.token_urlsafe(16))
RATE_LIMIT = 20
TRACE_STREAM = "vinhub:f04:traces"
REASON = "Contract test configuration"
# Biến hệ thống cần để mở tiến trình con. Không truyền biến nào khác của máy, tránh lọt key thật.
_SYSTEM_ENV = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LD_LIBRARY_PATH")
_PROVIDER_KEYS = ("OPENAI_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY")


def model_id(name: str) -> str:
    """ID trong catalog của một model router, do migration 027 đặt."""
    vendor = {"qwen": "alibaba", "gpt": "openai", "gemini": "google", "deepseek": "deepseek", "claude": "anthropic"}
    return f"irt_{vendor[name.split('-')[0]]}-{name.replace('.', '-')}"


@dataclass(frozen=True)
class App:
    id: str
    key: str
    key_id: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}


@dataclass
class Harness:
    http: httpx.Client
    upstream: MockUpstream
    admin: dict[str, str]
    names: Iterator[int] = field(default_factory=count)

    def manage(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """Gọi Management API bằng tài khoản Admin."""
        response = self.http.request(method, f"/api/v1{path}", json=body, headers=self.admin)
        assert response.is_success, response.text
        return response.json() if response.content else None

    def app(self, *models: str, egress: bool = True, policy: dict[str, Any] | None = None) -> App:
        """Ứng dụng có một key và policy router IRT đang chạy. Không nêu model thì dùng mọi model."""
        created = self.manage("POST", "/applications", {"name": f"Contract {next(self.names)}"})
        if egress:
            self.manage("PATCH", f"/applications/{created['id']}", {"allow_external_egress": True})
        key = self.manage("POST", f"/applications/{created['id']}/keys", {"name": "contract"})
        self.activate_policy(created["id"], *models, **(policy or {}))
        return App(created["id"], key["key"], key["id"])

    def activate_policy(self, app_id: str, *models: str, **changes: Any) -> dict[str, Any]:
        draft = self.manage("POST", "/admin/routing-policies", {
            "name": f"Contract policy {next(self.names)}", "application_id": app_id,
            "smart_routing": {"allowed_model_ids": [model_id(name) for name in models]}, **changes,
        })
        self.manage("POST", f"/admin/routing-policies/{draft['id']}/activate",
                    {"version": draft["version"], "confirm": True, "reason": REASON})
        return draft

    def chat(self, app: App, content: str | list[dict[str, Any]] = "Hello", *,
             headers: dict[str, str] | None = None, **body: Any) -> httpx.Response:
        messages = [{"role": "user", "content": content}] if isinstance(content, str) else content
        return self.http.post("/v1/chat/completions", headers=app.headers | (headers or {}),
                              json={"model": "auto", "messages": messages} | body)

    def trace(self, response: httpx.Response) -> dict[str, Any]:
        """Trace của một request. Gateway ghi trace theo lô nên phải chờ."""
        path = f"/api/v1/requests/{response.headers['x-request-id']}"
        deadline = time.monotonic() + 10
        while (found := self.http.get(path, headers=self.admin)).status_code == 404:
            assert time.monotonic() < deadline, "Trace was never stored"
            time.sleep(0.1)
        assert found.is_success, found.text
        return found.json()


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def _process(command: list[str], env: dict[str, str], workdir: Path, url: str) -> Iterator[None]:
    """Chạy một Gateway tới khi `/health` trả 200. Chạy ngoài thư mục repo để không đọc `.env` của máy."""
    log_path = workdir / "gateway.log"
    with log_path.open("wb") as log, subprocess.Popen(
        command, env=env, cwd=workdir, stdout=log, stderr=subprocess.STDOUT,
    ) as process:
        try:
            deadline = time.monotonic() + 90
            while True:
                try:
                    if httpx.get(f"{url}/health", timeout=2).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                if process.poll() is not None or time.monotonic() > deadline:
                    raise AssertionError(f"Gateway did not start:\n{log_path.read_text('utf-8', 'replace')[-4000:]}")
                time.sleep(0.2)
            yield
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
    assert EGRESS_MARKER not in log_path.read_text("utf-8", "replace"), "Gateway tried to leave this machine"


@pytest.fixture(scope="session")
def running_gateway(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Harness]:
    redis_url = os.getenv("P135_TEST_REDIS_URL")
    if not os.getenv("P135_TEST_POSTGRES_URL") or not redis_url:
        pytest.skip("Set P135_TEST_POSTGRES_URL and P135_TEST_REDIS_URL to dedicated test databases")
    workdir = tmp_path_factory.mktemp("gateway")
    with isolated_schema() as database_url, MockUpstream() as upstream, Redis.from_url(redis_url) as redis:
        # Trace dở của lần chạy trước thuộc schema đã xóa, để lại sẽ làm hỏng lô ghi đầu tiên.
        redis.delete(TRACE_STREAM)
        migrate(database_url)
        with open_postgres(database_url) as conn:
            # Catalog lấy từ migration 027. Admin thường xác minh từng hãng bằng key thật.
            conn.execute("UPDATE providers SET verified_at = now()")
            conn.execute("UPDATE models SET verified_at = now()")
        PostgresApplicationStore(database_url).add_user(*ADMIN, "platform_admin")
        port = _free_port()
        url = f"http://127.0.0.1:{port}"
        env = {name: os.environ[name] for name in _SYSTEM_ENV if name in os.environ} | {
            "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8",
            # LiteLLM tự tìm và nạp .env của repo nếu không ở chế độ này.
            "LITELLM_MODE": "PRODUCTION", "LITELLM_LOCAL_MODEL_COST_MAP": "True",
            "CONTRACT_UPSTREAM_URL": upstream.url,
            "APP_ENV": "production", "AUTH_SECRET": secrets.token_urlsafe(32),
            "DATABASE_URL": database_url, "REDIS_URL": redis_url,
            "ROUTER_URL": upstream.url + ROUTER_PATH, "ROUTER_CATALOG_TTL_S": "0", "ROUTER_TIMEOUT_MS": "1000",
            "TRACE_ASYNC_ENABLED": "true", "TRACE_FLUSH_INTERVAL_S": "0.2",
            "TRACE_SPOOL_PATH": str(workdir / "trace_spool.jsonl"),
            "POLICY_CACHE_TTL_S": "5", "GATEWAY_RATE_LIMIT_PER_MINUTE": str(RATE_LIMIT),
            # Ngắt mạch đếm chung cho mọi test; mở ngắn để một test làm lỗi provider không ảnh hưởng test sau.
            "F01_CIRCUIT_OPEN_SECONDS": "1",
        } | {name: f"synthetic-{name.lower()}" for name in _PROVIDER_KEYS}
        module = {"python": "tests.contract.python_gateway"}[request.config.getoption("--gateway")]
        command = [sys.executable, "-m", module, "--port", str(port)]
        with _process(command, env, workdir, url), httpx.Client(base_url=url, timeout=30, trust_env=False) as http:
            login = http.post("/api/v1/auth/login", json=dict(zip(("email", "password"), ADMIN, strict=True)))
            assert login.is_success, login.text
            yield Harness(http, upstream, {"Authorization": f"Bearer {login.json()['access_token']}"})
        redis.delete(TRACE_STREAM)


@pytest.fixture
def gateway(running_gateway: Harness) -> Harness:
    running_gateway.upstream.reset()
    return running_gateway
