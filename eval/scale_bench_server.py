"""Một bản backend cho benchmark scale ngang (`eval/run_scale_benchmark.py`).

Chạy đúng `src.main:app` với lifespan thật, PostgreSQL thật và Redis thật. Chỉ ba chỗ bị thay,
và chỉ trong tiến trình này:

- `litellm.acompletion` thành một hàm ngủ rồi trả câu trả lời mẫu, nên không có dữ liệu nào ra ngoài.
- IRT gọi router loopback thật, hoặc dùng MockTransport khi đo đối chứng.
- Bước xác minh catalog thành bản không gọi mạng, để dựng provider và model cho dữ liệu đo.

Ngoài ra tiến trình chặn mọi lần phân giải tên miền không phải máy local và đếm số lần bị chặn.
Với `SCALE_BENCH_AS_DEVELOP=1`, đường đọc PostgreSQL của một request chạy như nhánh develop
(xem `run_as_develop`), để benchmark có số của hệ thống trước khi sửa.

Tiến trình từ chối khởi động nếu thiếu `SCALE_BENCH=1`, để không ai chạy nhầm làm backend thật.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import socket
import sys
from ipaddress import ip_address
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ANSWER = "Synthetic benchmark answer from the mock provider."
FAKE_MODELS = ("qwen-flash", "gemini-3.1-flash-lite", "gpt-5.6-luna")


class EgressBlockedError(OSError):
    pass


def is_local_host(host: object) -> bool:
    name = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host or "")
    name = name.lower().rstrip(".")
    if name in {"localhost", ""}:
        return True
    try:
        return ip_address(name).is_loopback
    except ValueError:
        return False


def install_egress_guard(state: UpstreamState) -> None:
    """Block both DNS and socket connects, including numeric hosts that skip DNS."""
    def check(host):
        if not is_local_host(host):
            state.blocked_egress += 1
            raise EgressBlockedError("Benchmark permits loopback only.")

    resolve = socket.getaddrinfo
    connect = socket.socket.connect
    connect_ex = socket.socket.connect_ex

    def guarded_resolve(host, *args, **kwargs):
        check(host)
        return resolve(host, *args, **kwargs)

    def guarded_connect(sock, address):
        if isinstance(address, tuple):
            check(address[0])
        return connect(sock, address)

    def guarded_connect_ex(sock, address):
        if isinstance(address, tuple):
            check(address[0])
        return connect_ex(sock, address)

    socket.getaddrinfo = guarded_resolve
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex


class UpstreamState:
    """Độ trễ giả của provider và số lượt gọi đang chờ, đọc qua `/_bench/upstream`."""

    def __init__(self, delay_ms: float = 0.0) -> None:
        self.delay_ms = delay_ms
        self.calls = 0
        self.active = 0
        self.peak_active = 0
        self.blocked_egress = 0
        self.redis_fallbacks = 0

    def reset(self) -> None:
        self.calls = self.peak_active = self.redis_fallbacks = 0

    def snapshot(self) -> dict[str, float | int]:
        return {
            "delay_ms": self.delay_ms, "calls": self.calls,
            "active": self.active, "peak_active": self.peak_active,
            "blocked_egress": self.blocked_egress, "redis_fallbacks": self.redis_fallbacks,
        }


def make_completion(state: UpstreamState):
    async def complete(**_options: Any) -> SimpleNamespace:
        state.calls += 1
        state.active += 1
        state.peak_active = max(state.peak_active, state.active)
        try:
            if state.delay_ms > 0:
                await asyncio.sleep(state.delay_ms / 1000)
        finally:
            state.active -= 1
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=ANSWER), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=40, completion_tokens=20, total_tokens=60),
        )

    return complete


def fake_irt_response(request):
    import json

    from httpx import Response

    if request.url.path == "/health":
        return Response(200, json={"order_cheap_to_expensive": FAKE_MODELS, "disabled_models": []})
    if request.url.path == "/models":
        return Response(200, json={"models": [{"name": model, "api_model": model} for model in FAKE_MODELS]})
    body = json.loads(request.content)
    allowed = [model for model in FAKE_MODELS if model in body["candidates"]]
    if not allowed:
        return Response(422, json={"error": "no candidates"})
    return Response(200, json={
        "model": allowed[0], "P": {model: 0.9 for model in allowed},
        "fallback_chain": allowed, "mode": body.get("mode"), "reason": "benchmark fixture",
    })


def run_as_develop() -> None:
    """Trả đường đọc PostgreSQL của một request về cách chạy của nhánh develop. Gọi trước khi app khởi động.

    - `IrtRouter` đọc catalog đồng bộ ngay trên event loop.
    - Bước đọc đó nạp cả policy, phiên bản và lịch sử kích hoạt qua `policy_transaction`.
    - Mỗi lượt đọc của bước xác thực key và bước gắn policy mượn một kết nối riêng.

    Chỉ dùng cho các cấu hình "code hiện tại" của benchmark, để đo được hệ thống trước khi sửa.
    """
    from contextlib import contextmanager

    import src.api.gateway as gateway_api
    import src.services.active_gateway as active_gateway
    import src.services.smart_routing.irt_router as router
    from src.services.postgres_policy_store import policy_transaction
    from src.services.smart_routing.model_registry import DynamicModelRegistry

    async def on_event_loop(func, /, *args, **kwargs):
        return func(*args, **kwargs)

    @contextmanager
    def separate_connections(_url: str):
        yield

    def full_store_registry(cls, database_url: str, *, resolver=None):
        return cls(store_factory=lambda: policy_transaction(database_url, write=False), resolver=resolver)

    router.to_thread = on_event_loop
    gateway_api.shared_connection = separate_connections
    active_gateway.shared_connection = separate_connections
    DynamicModelRegistry.for_postgres = classmethod(full_store_registry)


def build_app(state: UpstreamState, *, router_mode: str = "real"):
    """Gắn các bản giả rồi trả về `src.main.app`. Tách riêng để test gọi được mà không mở cổng."""
    import litellm

    import src.main as main
    from src.api.admin_policy import get_catalog_verifier
    from src.services.catalog_verification import CatalogVerifier

    class OfflineVerifier(CatalogVerifier):
        def verify_provider(self, provider, *, api_key=None) -> None:
            return None

        def verify_model(self, provider, model) -> None:
            return None

    litellm.acompletion = make_completion(state)
    if router_mode == "fake":
        from httpx import MockTransport

        client_class = main.IrtRouterClient

        def fake_client(*args, **kwargs):
            return client_class(*args, **kwargs, transport=MockTransport(fake_irt_response))

        main.IrtRouterClient = fake_client
    app = main.app

    class RedisFallbackCounter(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if isinstance(record.msg, str) and record.msg.startswith("rate_limit redis_unavailable"):
                state.redis_fallbacks += 1

    logging.getLogger("src.services.rate_limit").addHandler(RedisFallbackCounter())
    # Hàm không tham số: FastAPI không được suy tham số `transport` của lớp thành tham số request.
    app.dependency_overrides[get_catalog_verifier] = lambda: OfflineVerifier()

    @app.get("/_bench/upstream", include_in_schema=False)
    async def read_upstream() -> dict[str, float | int]:
        return state.snapshot()

    @app.post("/_bench/echo", include_in_schema=False)
    async def echo() -> dict[str, bool]:
        # Endpoint rỗng: máy bắn tải gọi vào đây để đo trần của chính nó.
        return {"ok": True}

    @app.post("/_bench/upstream", include_in_schema=False)
    async def set_upstream(delay_ms: float = 0.0) -> dict[str, float | int]:
        state.delay_ms = max(delay_ms, 0.0)
        state.reset()
        return state.snapshot()

    return app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    if os.environ.get("SCALE_BENCH") != "1":
        print("Chỉ chạy qua eval/run_scale_benchmark.py (thiếu SCALE_BENCH=1).", file=sys.stderr)
        return 2

    import uvicorn

    state = UpstreamState()
    install_egress_guard(state)
    app = build_app(state, router_mode=os.environ.get("SCALE_BENCH_ROUTER", "real"))
    if os.environ.get("SCALE_BENCH_AS_DEVELOP") == "1":
        run_as_develop()
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
