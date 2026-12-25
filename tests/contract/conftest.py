"""Dựng một Gateway thật và dữ liệu thử cho kiểm thử hợp đồng.

Test chỉ nói chuyện với Gateway qua HTTP, nên cùng một bộ test dùng được cho mọi bản Gateway.
PostgreSQL và Redis là thật; hãng model và router IRT là `MockUpstream`. Với `--gateway go`, Gateway Go đứng trước
Gateway Python, nhận mọi request `/v1` và tự gọi hãng model.
"""

from __future__ import annotations

import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from itertools import count
from pathlib import Path
from typing import Any, TypeVar

import httpx
import pytest
from cryptography.fernet import Fernet
from redis import Redis

from src.db import migrate, open_postgres
from src.services.internal_auth import new_key_pair
from src.services.postgres_applications import PostgresApplicationStore
from tests.contract.mock_upstream import LANGFUSE_PATH, ROUTER_PATH, MockUpstream
from tests.contract.python_gateway import EGRESS_MARKER
from tests.fixtures.postgres import isolated_schema

T = TypeVar("T")
ROOT = Path(__file__).resolve().parents[2]
ADMIN = ("contract-admin@example.test", secrets.token_urlsafe(16))
RATE_LIMIT = 20
# Model dùng khi router lỗi. Cố ý không phải model rẻ nhất để phân biệt với cách xếp theo giá.
DEFAULT_MODEL = "deepseek-v4-flash"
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
    policy_id: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}


def _allow(models: tuple[str, ...]) -> dict[str, Any]:
    return {"smart_routing": {"allowed_model_ids": [model_id(name) for name in models]}}


@dataclass
class Harness:
    http: httpx.Client
    upstream: MockUpstream
    admin: dict[str, str]
    names: Iterator[int] = field(default_factory=count)
    # FastAPI, nơi phục vụ Management API. Mặc định cũng là Gateway đang thử.
    backend: httpx.Client | None = None

    def __post_init__(self) -> None:
        self.backend = self.backend or self.http

    def forwarded(self) -> int:
        """Số request mà Gateway Go đã chuyển sang Python."""
        if self.http is self.backend:
            return 0
        counts = re.findall(r'^gateway_http_request_duration_seconds_count\{forwarded="true".*\} (\d+)$',
                            self.http.get("/metrics").text, re.MULTILINE)
        return sum(map(int, counts))

    def manage(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """Gọi Management API bằng tài khoản Admin."""
        response = self.backend.request(method, f"/api/v1{path}", json=body, headers=self.admin)
        assert response.is_success, response.text
        return response.json() if response.content else None

    def app(self, *models: str, egress: bool = True, policy: dict[str, Any] | None = None) -> App:
        """Ứng dụng có một key và policy router IRT đang chạy. Không nêu model thì dùng mọi model."""
        created = self.manage("POST", "/applications", {"name": f"Contract {next(self.names)}"})
        if egress:
            self.manage("PATCH", f"/applications/{created['id']}", {"allow_external_egress": True})
        key = self.manage("POST", f"/applications/{created['id']}/keys", {"name": "contract"})
        draft = self.manage("POST", "/admin/routing-policies", {
            "name": f"Contract policy {next(self.names)}", "application_id": created["id"],
            **_allow(models), **(policy or {}),
        })
        self._activate(draft)
        return App(created["id"], key["key"], key["id"], draft["id"])

    def change_policy(self, app: App, *models: str, **changes: Any) -> None:
        """Tạo phiên bản mới của policy và kích hoạt ngay."""
        path = f"/admin/routing-policies/{app.policy_id}"
        self._activate(self.manage("PATCH", path, _allow(models) | changes))

    def guard(self, app: App, **config: Any) -> None:
        """Gắn thêm một guardrail dùng chung. PII và injection tắt mặc định để test chỉ thấy luật đang thử."""
        draft = self.manage("POST", "/admin/guardrail-policies", {
            "name": f"Contract guardrail {next(self.names)}",
            "pii": {"enabled": False}, "prompt_injection": {"enabled": False}, **config,
        })
        self.manage("POST", f"/admin/guardrail-policies/{draft['id']}/deploy",
                    {"version": draft["version"], "application_ids": [app.id], "confirm": True, "reason": REASON})

    def _activate(self, draft: dict[str, Any]) -> None:
        self.manage("POST", f"/admin/routing-policies/{draft['id']}/activate",
                    {"version": draft["version"], "confirm": True, "reason": REASON})

    def chat(self, app: App, content: str | list[dict[str, Any]] = "Hello", *,
             headers: dict[str, str] | None = None, **body: Any) -> httpx.Response:
        messages = [{"role": "user", "content": content}] if isinstance(content, str) else content
        return self.http.post("/v1/chat/completions", headers=app.headers | (headers or {}),
                              json={"model": "auto", "messages": messages} | body)

    def trace(self, response: httpx.Response) -> dict[str, Any]:
        """Trace của một request. Gateway ghi trace theo lô nên phải chờ."""
        path = f"/api/v1/requests/{response.headers['x-request-id']}"

        def read() -> dict[str, Any] | None:
            found = self.backend.get(path, headers=self.admin)
            assert found.status_code in (200, 404), found.text
            return found.json() if found.is_success else None

        return wait_for(read, "Trace was never stored")

    def trace_ids(self, app: App) -> list[str]:
        page = self.backend.get("/api/v1/requests", params={"application_id": app.id}, headers=self.admin)
        assert page.is_success, page.text
        return [item["id"] for item in page.json()["items"]]


def wait_for(read: Callable[[], T], message: str) -> T:
    deadline = time.monotonic() + 10
    while not (value := read()):
        assert time.monotonic() < deadline, message
        time.sleep(0.05)
    return value


def _free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def _process(name: str, command: list[str], env: dict[str, str], workdir: Path, url: str) -> Iterator[httpx.Client]:
    """Chạy một Gateway tới khi `/health` trả 200. Chạy ngoài thư mục repo để không đọc `.env` của máy."""
    log_path = workdir / f"{name}.log"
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
            with httpx.Client(base_url=url, timeout=30, trust_env=False) as client:
                yield client
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
    assert EGRESS_MARKER not in log_path.read_text("utf-8", "replace"), "Gateway tried to leave this machine"


@contextmanager
def _go_gateway(env: dict[str, str], workdir: Path, backend: str) -> Iterator[httpx.Client]:
    go = shutil.which("go")
    assert go, "Install Go to test the Go gateway"
    binary = workdir / "gateway.exe"  # Windows cần đuôi này, hệ khác bỏ qua
    subprocess.run([go, "build", "-o", str(binary), "./cmd/gateway"], cwd=ROOT / "gateway", check=True)
    address = f"127.0.0.1:{_free_port()}"
    env = env | {
        "GATEWAY_ADDRESS": address, "AI_SERVICE_URL": backend, "GATEWAY_TRACE_DIR": str(workdir / "traces"),
        "GATEWAY_TEST_PROVIDER_URL": env["CONTRACT_UPSTREAM_URL"],
    }
    with _process("go", [str(binary)], env, workdir, f"http://{address}") as client:
        yield client


@contextmanager
def start_gateway(
    workdir: Path, redis_url: str, upstream: Callable[[str], MockUpstream] = MockUpstream, *, go: bool, **settings: str,
) -> Iterator[Harness]:
    """Chạy Gateway trên một schema trống, có Gateway Go đứng trước nếu `go`. `settings` ghi đè biến môi trường."""
    signing_key, public_key = new_key_pair("contract")
    with (isolated_schema() as database_url, upstream(public_key) as provider, Redis.from_url(redis_url) as redis):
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
            "CONTRACT_UPSTREAM_URL": provider.url,
            # Gateway Go chỉ gọi máy chủ giả ở môi trường test. Hai Gateway phải cùng môi trường mới đếm chung hạn mức.
            "APP_ENV": "test" if go else "production", "AUTH_SECRET": secrets.token_urlsafe(32),
            "INTERNAL_AUTH_SIGNING_KEY": signing_key, "INTERNAL_AUTH_PUBLIC_KEYS": public_key,
            "DATABASE_URL": database_url, "REDIS_URL": redis_url,
            "ROUTER_URL": provider.url + ROUTER_PATH, "ROUTER_CATALOG_TTL_S": "0", "ROUTER_TIMEOUT_MS": "1000",
            "ROUTER_DEFAULT_MODEL": DEFAULT_MODEL,
            "F01_RESPONSE_CACHE_KEY": Fernet.generate_key().decode(), "F01_RESPONSE_CACHE_REDIS_URL": redis_url,
            # Mặc định 50 ms quá sát trên máy đang bận.
            "F01_RESPONSE_CACHE_TIMEOUT_MS": "500",
            "TRACE_ASYNC_ENABLED": "true", "TRACE_FLUSH_INTERVAL_S": "0.2",
            "TRACE_SPOOL_PATH": str(workdir / "trace_spool.jsonl"),
            "LANGFUSE_ENABLED": "true", "LANGFUSE_HOST": provider.url + LANGFUSE_PATH,
            "LANGFUSE_PUBLIC_KEY": "synthetic-public", "LANGFUSE_SECRET_KEY": "synthetic-secret",
            "POLICY_CACHE_TTL_S": "5", "GATEWAY_RATE_LIMIT_PER_MINUTE": str(RATE_LIMIT),
            # Ngắt mạch đếm chung cho mọi test; mở ngắn để một test làm lỗi provider không ảnh hưởng test sau.
            "F01_CIRCUIT_OPEN_SECONDS": "1",
        } | {name: f"synthetic-{name.lower()}" for name in _PROVIDER_KEYS} | settings
        command = [sys.executable, "-m", "tests.contract.python_gateway", "--port", str(port)]
        in_front = _go_gateway(env, workdir, url) if go else nullcontext()
        with _process("python", command, env, workdir, url) as backend, in_front as front:
            login = backend.post("/api/v1/auth/login", json=dict(zip(("email", "password"), ADMIN, strict=True)))
            assert login.is_success, login.text
            admin = {"Authorization": f"Bearer {login.json()['access_token']}"}
            yield Harness(front or backend, provider, admin, backend=backend)
        redis.delete(TRACE_STREAM)


@pytest.fixture(scope="session")
def running_gateway(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Harness]:
    redis_url = os.getenv("P135_TEST_REDIS_URL")
    if not os.getenv("P135_TEST_POSTGRES_URL") or not redis_url:
        pytest.skip("Set P135_TEST_POSTGRES_URL and P135_TEST_REDIS_URL to dedicated test databases")
    go = request.config.getoption("--gateway") == "go"
    with start_gateway(tmp_path_factory.mktemp("gateway"), redis_url, go=go) as harness:
        yield harness


@pytest.fixture
def gateway(running_gateway: Harness) -> Harness:
    running_gateway.upstream.reset()
    return running_gateway


@pytest.fixture
def answered_without_python(request: pytest.FixtureRequest, gateway: Harness) -> Iterator[None]:
    """Gateway Go phải tự trả lời mọi request. Test có đánh dấu `routed` thì ngược lại, phải có request sang Python."""
    before = gateway.forwarded()
    yield
    if gateway.http is not gateway.backend:
        assert (gateway.forwarded() > before) is (request.node.get_closest_marker("routed") is not None)
