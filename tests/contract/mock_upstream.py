"""Máy chủ HTTP giả cho năm hãng model, router IRT và Langfuse.

Gateway cần thử gọi tới đây như gọi hãng thật. Mọi request nhận được đều được ghi lại, nên test kiểm tra
được cả nội dung đã rời Gateway. Mỗi model trả lời theo hàng đợi đặt bằng `script`; hết hàng đợi thì
trả câu mặc định.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field, replace
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from src.services.internal_auth import HEADER, ROUTER, InternalAuthError, TokenVerifier

# Địa chỉ thật của từng hãng và đường dẫn thay thế trên máy chủ giả.
VENDOR_PATHS = {
    "https://api.openai.com/v1": "/openai",
    "https://api.anthropic.com/v1": "/anthropic",
    "https://api.deepseek.com/v1": "/deepseek",
    "https://dashscope-intl.aliyuncs.com/compatible-mode/v1": "/alibaba",
    "https://generativelanguage.googleapis.com/v1beta": "/gemini",
}
ROUTER_PATH = "/router"
LANGFUSE_PATH = "/langfuse"

# Bốn model rẻ nhất thuộc bốn hãng và một model đắt, đủ để thử thứ tự dự phòng. Rẻ trước, đắt sau.
ROUTER_MODELS = ("qwen-flash", "gpt-5.6-luna", "gemini-3.1-flash-lite", "deepseek-v4-flash", "claude-sonnet-5-5")
_GEMINI_PATH = re.compile(r"/gemini/models/([^/:]+):generateContent$")


@dataclass(frozen=True)
class Reply:
    """Một câu trả lời của provider.

    `echo` trả lại nguyên văn message cuối đã nhận, `drop` cắt kết nối, `raw` trả chuỗi không phải JSON.
    """

    text: str | None = "Synthetic answer"
    status: int = 200
    finish: str = "stop"
    delay_s: float = 0.0
    tool_calls: tuple[tuple[str, dict[str, Any]], ...] = ()
    usage: tuple[int, int] | None = (20, 40)
    echo: bool = False
    drop: bool = False
    raw: str | None = None


@dataclass(frozen=True)
class Call:
    vendor: str
    model: str
    path: str
    headers: dict[str, str]
    body: dict[str, Any]


@dataclass
class RouterState:
    """Hành vi của router giả. `pick` ép model được chọn; mặc định là model rẻ nhất trong ứng viên."""

    pick: str | None = None
    status: int = 200
    delay_s: float = 0.0
    raw: str | None = None
    models: tuple[str, ...] = ROUTER_MODELS
    routes: list[dict[str, Any]] = field(default_factory=list)
    route_headers: list[dict[str, str]] = field(default_factory=list)
    latencies: list[dict[str, Any]] = field(default_factory=list)
    rejected: list[str] = field(default_factory=list)


class MockUpstream:
    """`router_keys` là khóa công khai của bên gọi. Có khóa thì router giả đòi token nội bộ như router thật."""

    handler: type[Handler] | None = None

    def __init__(self, router_keys: str = "") -> None:
        self._lock = threading.Lock()
        self._verifier = TokenVerifier(router_keys, ROUTER)
        self.reset()
        upstream = self

        class Owned(self.handler or Handler):
            owner = upstream

        self._server = _QuietServer(("127.0.0.1", 0), Owned)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> MockUpstream:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()

    def reset(self) -> None:
        with self._lock:
            self.calls: list[Call] = []
            self.router = RouterState()
            self.spans: list[dict[str, Any]] = []
            self._scripts: dict[str, deque[Reply]] = defaultdict(deque)

    def script(self, model: str, *replies: Reply) -> None:
        with self._lock:
            self._scripts[model].extend(replies)

    def models_called(self) -> list[str]:
        return [call.model for call in self.calls]

    def sent(self) -> str:
        """Toàn bộ nội dung đã rời Gateway, để kiểm tra không có dữ liệu gốc."""
        bodies = [call.body for call in self.calls] + self.router.routes + self.router.latencies + self.spans
        return json.dumps(bodies, ensure_ascii=False)

    def telemetry(self, request_id: str) -> list[dict[str, Any]]:
        """Các span Langfuse đã nhận của một request."""
        trace_id = sha256(request_id.encode()).hexdigest()[:32]
        return [span for span in list(self.spans) if span["traceId"] == trace_id]

    def router_accepts(self, path: str, token: str | None) -> bool:
        if path == "/health" or not self._verifier.configured:
            return True
        try:
            self._verifier.verify(token)
        except InternalAuthError:
            self.router.rejected.append(path)
            return False
        return True

    def record(self, call: Call) -> Reply:
        with self._lock:
            self.calls.append(call)
            queue = self._scripts[call.model]
            return queue.popleft() if queue else Reply(f"Synthetic answer from {call.model}")


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, _request: object, _address: object) -> None:
        """Gateway hủy lượt gọi khi hết giờ là chuyện bình thường trong test."""


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    owner: MockUpstream

    def log_message(self, *_args: object) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802 - tên do http.server quy định
        router = self.owner.router
        if not self._router_accepts():
            return
        if router.status != 200:
            self._send(router.status, {"detail": "synthetic router failure"})
        elif self.path == f"{ROUTER_PATH}/health":
            self._send(200, {"status": "ok", "order_cheap_to_expensive": list(router.models), "disabled_models": []})
        elif self.path == f"{ROUTER_PATH}/models":
            self._send(200, {"models": [{"name": m, "api_model": m, "enabled": True} for m in router.models]})
        else:
            self._send(404, {"detail": "unknown path"})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("content-length") or 0)))
        path = self.path.partition("?")[0]
        if path.startswith(f"{ROUTER_PATH}/"):
            if self._router_accepts():
                self._router(path.removeprefix(ROUTER_PATH), body)
            return
        if path == f"{LANGFUSE_PATH}/api/public/otel/v1/traces":
            self.owner.spans.extend(
                span for resource in body["resourceSpans"] for scope in resource["scopeSpans"] for span in scope["spans"]
            )
            self._send(200, {})
            return
        gemini = _GEMINI_PATH.search(path)
        model = gemini.group(1) if gemini else body.get("model", "")
        reply = self.owner.record(Call(
            vendor=path.split("/")[1], model=model, path=path, body=body,
            headers={name.lower(): value for name, value in self.headers.items()},
        ))
        if reply.echo:
            text = body["contents"][-1]["parts"][-1]["text"] if gemini else body["messages"][-1]["content"]
            reply = replace(reply, text=text)
        time.sleep(reply.delay_s)
        if reply.drop:
            self.close_connection = True
            return
        if reply.raw is not None:
            self._send_text(reply.status, reply.raw)
        elif reply.status != 200:
            message = "synthetic upstream detail"
            self._send(reply.status, {"error": {"message": message, "type": "synthetic", "code": reply.status}})
        else:
            self._send(200, _gemini_answer(model, reply) if gemini else _openai_answer(model, reply))

    def _router_accepts(self) -> bool:
        path = self.path.removeprefix(ROUTER_PATH)
        accepted = self.owner.router_accepts(path, self.headers.get(HEADER))
        if not accepted:
            self._send(401, {"detail": {"code": "INTERNAL_AUTH_REQUIRED"}})
        return accepted

    def _router(self, path: str, body: dict[str, Any]) -> None:
        router = self.owner.router
        if path == "/latency":
            router.latencies.append(body)
            self._send(200, {"status": "ok"})
            return
        router.routes.append(body)
        router.route_headers.append({name.lower(): value for name, value in self.headers.items()})
        time.sleep(router.delay_s)
        if router.raw is not None:
            self._send_text(router.status, router.raw)
            return
        allowed = [model for model in router.models if model in body["candidates"]]
        if router.status != 200 or not allowed:
            self._send(router.status if router.status != 200 else 422, {"detail": "synthetic router failure"})
            return
        pick = router.pick or allowed[0]
        self._send(200, {
            "model": pick, "mode": body.get("mode", "can_bang"), "tau": body.get("tau"),
            "P": {model: 0.9 if model == pick else 0.6 for model in allowed},
            "fallback_chain": [pick, *(model for model in allowed if model != pick)], "reason": "contract fixture",
        })

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        self._send_text(status, json.dumps(payload, ensure_ascii=False))

    def _send_text(self, status: int, text: str) -> None:
        data = text.encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _openai_answer(model: str, reply: Reply) -> dict[str, Any]:
    message: dict[str, Any] = {"role": "assistant", "content": reply.text}
    if reply.tool_calls:
        message["tool_calls"] = [
            {"id": f"call_{index}", "type": "function",
             "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}}
            for index, (name, arguments) in enumerate(reply.tool_calls)
        ]
    answer: dict[str, Any] = {
        "id": "chatcmpl-synthetic", "object": "chat.completion", "created": 1_800_000_000, "model": model,
        "choices": [{"index": 0, "message": message, "finish_reason": reply.finish}],
    }
    if reply.usage is not None:
        prompt, completion = reply.usage
        answer["usage"] = {
            "prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion,
        }
    return answer


def _gemini_answer(model: str, reply: Reply) -> dict[str, Any]:
    parts: list[dict[str, Any]] = [{"text": reply.text}] if reply.text else []
    parts += [
        {"functionCall": {"name": name, "args": arguments}, "thoughtSignature": "c3ludGhldGlj"}
        for name, arguments in reply.tool_calls
    ]
    reasons = {"stop": "STOP", "tool_calls": "STOP", "length": "MAX_TOKENS", "content_filter": "SAFETY"}
    answer: dict[str, Any] = {
        "candidates": [{
            "content": {"role": "model", "parts": parts}, "finishReason": reasons[reply.finish], "index": 0,
        }],
        "modelVersion": model,
    }
    if reply.usage is not None:
        prompt, completion = reply.usage
        answer["usageMetadata"] = {
            "promptTokenCount": prompt, "candidatesTokenCount": completion, "totalTokenCount": prompt + completion,
        }
    return answer
