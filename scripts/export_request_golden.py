"""Xuất mẫu request của `/v1/chat/completions` kèm câu trả lời của Python, để Gateway Go từ chối giống hệt (FR-013-02).

Chạy từ thư mục gốc của repo:

    python -m scripts.export_request_golden           # sinh lại mẫu
    python -m scripts.export_request_golden --check   # báo lỗi nếu mẫu đã cũ

Câu trả lời lấy từ chính route FastAPI. Request đi tới bước chọn policy thì `error` là null và `request` là những gì
Gateway hiểu được từ body.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from random import Random
from typing import Any, Literal, get_args, get_origin
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.deps import get_store
from src.api.gateway import CompletionRequest, gateway_caller, router
from src.models.f02 import CallerContext
from src.models.observability import RoutingMetadata
from src.services.gateway import Gateway
from src.services.playground import RoutingError
from src.services.rate_limit import SlidingWindowRateLimiter
from src.services.response_cache import CachedResponse, MemoryCacheStore, ResponseCache

OUTPUT = Path(__file__).resolve().parents[1] / "gateway" / "testdata" / "golden" / "completions.json"
RANDOM_CASES = 300
ACCEPTED = 418


class _Gateway(Gateway):
    """Dừng ngay trước bước chọn policy: từ đó trở đi không còn là kiểm tra request."""

    understood: dict[str, Any]

    async def route(self, caller: Any, messages: Any, temperature: float | None, *, model: str = "auto", **kwargs: Any) -> dict:
        self.understood = {"model": model, "temperature": temperature}
        return await super().route(caller, messages, temperature, model=model, **kwargs)

    async def _resolve(
        self, caller: Any, messages: Any, at: Any, *, max_output_tokens: int | None = None, options: Any = None,
    ) -> Any:
        self.understood |= {
            # Go giữ số nguyên 64 bit. Lớn hơn mức này thì trần của server vẫn thắng.
            "max_output_tokens": max_output_tokens and min(max_output_tokens, 2**63 - 1),
            "messages": [
                [message.role, message.content, message.tool_call_id or "",
                 [[call.id, call.function.name, call.function.arguments] for call in message.tool_calls]]
                for message in messages
            ],
            "options": json.dumps(options.body(), ensure_ascii=False) if options else "",
        }
        raise RoutingError(ACCEPTED, "ACCEPTED", "accepted")


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_store] = lambda: None
    app.dependency_overrides[gateway_caller] = lambda: CallerContext(user_id="user", application_id="app", source="gateway_key")
    app.state.gateway = object.__new__(_Gateway)
    app.state.gateway.__dict__.update(fault_injection_app_ids=frozenset(), clock=type("Clock", (), {"now_ms": lambda _: 0})())
    app.state.gateway_rate_limiter = SlidingWindowRateLimiter(0)
    return TestClient(app)


# --- Sinh body -------------------------------------------------------------------------------------------------------

class Raw(str):
    """Đoạn JSON viết nguyên văn, cho những cách viết mà json.dumps không tạo ra."""


class Pairs(list):
    """Object viết bằng danh sách cặp khóa và giá trị, để có khóa lặp lại."""


def dump(value: Any) -> str:
    if isinstance(value, Raw):
        return str(value)
    if isinstance(value, dict):
        value = Pairs(value.items())
    if isinstance(value, Pairs):
        return "{" + ", ".join(f"{json.dumps(key)}: {dump(item)}" for key, item in value) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(map(dump, value)) + "]"
    return json.dumps(value, ensure_ascii=False)


USER = {"role": "user", "content": "Xin chào"}
CALL = {"id": "call_1", "type": "function", "function": {"name": "lookup", "arguments": "{}"}}
TOOL = {"type": "function", "function": {
    "name": "lookup", "description": "Tra cứu", "parameters": {"type": "object", "properties": {}}, "strict": True,
}}
ANSWER = {"role": "tool", "tool_call_id": "call_1", "content": "kết quả"}
SCHEMA = {"type": "json_schema", "json_schema": {
    "name": "reply", "description": "Câu trả lời", "schema": {"type": "object"}, "strict": False,
}}
SEEDS: tuple[dict[str, Any], ...] = (
    {"model": "auto", "messages": [USER]},
    {"model": "auto", "messages": [{"role": "system", "content": "Ngắn gọn"}, USER], "temperature": 0.5, "stream": False,
     "max_tokens": 10, "max_completion_tokens": 20},
    {"model": "auto", "messages": [USER, {"role": "assistant", "content": None, "tool_calls": [CALL]}, ANSWER],
     "tools": [TOOL], "tool_choice": "auto", "parallel_tool_calls": True},
    {"model": "auto", "messages": [USER], "tools": [TOOL], "tool_choice": {"type": "function", "function": {"name": "lookup"}}},
    {"model": "auto", "messages": [USER], "response_format": SCHEMA},
    {"model": "auto", "messages": [USER], "functions": [{"name": "lookup"}], "function_call": {"name": "lookup"}},
    {"model": "auto", "messages": [USER, {"role": "assistant", "content": None, "function_call": {"name": "lookup"}},
                                   {"role": "function", "name": "lookup", "content": "x"}]},
    {"model": "auto", "messages": [{"role": "user", "name": "Lan", "content": [{"type": "text", "text": "x"}]}]},
)
# Giá trị hay làm hai bản hiểu khác nhau: kiểu gần giống, giới hạn, khoảng trắng Unicode, số viết lạ.
VALUES: tuple[Any, ...] = (
    None, True, False, 0, 1, 2, -1, 3, 128, 0.0, 1.0, 1.5, 2.0, 2.1, 10**30, "", " ", "x", "0", "1", "true", "TRUE", "yes", "Off", "maybe",
    "auto", "none", "required", "any", "function", "user", "assistant", "tool", "system", "developer", "text", "json_object",
    "json_schema", "xml", "lookup", "other", "có dấu", "call_1", "call_2", "a b", "x\n", "\n", "{}", "[]", "a" * 64, "a" * 65, "é" * 128,
    "é" * 129, "\u00a0\u2003\u3000", "\x1c\x1f\x85", "\u200b", "[simulate-timeout]", " [simulate-timeout] x", "😀",
    [], {}, [1], [""], [[]], [{}], {"a": 1}, {"name": "lookup"}, {"type": "text"}, {"type": "json_object", "json_schema": None},
    {"type": "function"}, USER, CALL, TOOL, ANSWER, SCHEMA, [USER], [CALL], [TOOL], [CALL, CALL], [TOOL, TOOL],
    Raw("1e0"), Raw("1E2"), Raw("-0"), Raw("-0.0"), Raw("1e-400"), Raw("1e400"), Raw("2.0000000000000001"), Raw("0.10"), Raw('"\\u0061uto"'),
    Raw('"\\ud83d\\ude00"'), Raw('"\\/"'), Raw(' [ ] '), Raw(' { } '), Raw(" null "),
)
KEYS = ("model", "messages", "temperature", "stream", "max_tokens", "max_completion_tokens", "tools", "tool_choice",
        "parallel_tool_calls", "response_format", "functions", "function_call", "role", "content", "tool_calls", "tool_call_id",
        "name", "id", "type", "function", "arguments", "description", "parameters", "strict", "schema", "schema_", "json_schema",
        "n", "Model", "")
BROKEN = ("", " ", "{", "}", "[]", "null", "1", '"text"', "{}", "{} {}", "{},", '{"model": }', "{'model': 1}", '{"model": 01}',
          '{"model": 1.}', '{"model": +1}', '{"model": "a\nb"}', '{"model": "\\x"}', '{"model": "\\u12"}', '{"a": 1,}', "[1,]", "tru",
          "\ufeff", "\ufeff" + dump(SEEDS[0]), " \t\r\n" + dump(SEEDS[0]) + "\n", "\u00a0" + dump(SEEDS[0]), dump(SEEDS[0]) + "x",
          dump(SEEDS[0]) + "\x00")


def _spots(value: Any) -> Iterator[tuple[Any, Any]]:
    """Mọi vị trí có thể sửa trong một body."""
    if isinstance(value, dict):
        for key in value:
            yield value, key
            yield from _spots(value[key])
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield value, index
            yield from _spots(item)


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    if isinstance(value, dict):
        yield value
    for item in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()):
        yield from _objects(item)


def _replace(value: Any, target: Any, new: Any) -> Any:
    if value is target:
        return new
    if isinstance(value, Pairs):
        return Pairs((key, _replace(item, target, new)) for key, item in value)
    if isinstance(value, dict):
        return {key: _replace(item, target, new) for key, item in value.items()}
    return [_replace(item, target, new) for item in value] if isinstance(value, list) else value


def mutate(random: Random) -> str:
    body: Any = deepcopy(random.choice(SEEDS))
    for _ in range(random.choice((1, 1, 1, 2, 2, 3))):
        action = random.random()
        if action < 0.55:
            holder, key = random.choice(list(_spots(body)) or [(body, "model")])
            holder[key] = deepcopy(random.choice(VALUES))
        elif action < 0.7:
            holder, key = random.choice(list(_spots(body)) or [(body, "model")])
            holder.pop(key, None) if isinstance(holder, dict) else holder.pop(key)
        elif action < 0.8:
            holder, key = random.choice(list(_spots(body)) or [(body, "model")])
            if isinstance(holder, list):
                holder.insert(key, deepcopy(holder[key]))
        else:
            random.choice(list(_objects(body)))[random.choice(KEYS)] = deepcopy(random.choice(VALUES))
    if random.random() < 0.1:
        target = random.choice([item for item in _objects(body) if item] or [body])
        pairs = Pairs(target.items())
        if pairs:
            pairs.insert(random.randrange(len(pairs) + 1), (random.choice(pairs)[0], random.choice(VALUES)))
            body = _replace(body, target, pairs)
    return dump(body)


def conversation(random: Random) -> str:
    """Hội thoại đúng schema với tool call xếp ngẫu nhiên, để thử các luật ghép tool."""
    ids = ("call_1", "call_1", "call_2", "call_3")
    messages = [random.choice((
        {"role": "user", "content": random.choice(("x", " ", "\x1c", "[simulate-timeout]", "\u200b"))},
        {"role": "assistant", "content": random.choice((None, "x")), "tool_calls": [
            CALL | {"id": random.choice(ids)} for _ in range(random.choice((1, 1, 2)))]},
        {"role": "tool", "content": "x", "tool_call_id": random.choice(ids), "name": "lookup"},
        {"role": "tool", "content": "x", "tool_call_id": random.choice(ids)},
    )) for _ in range(random.randint(1, 4))]
    named = {"type": "function", "function": {"name": random.choice(("a", "b"))}}
    return dump({
        "model": "auto", "messages": messages, "stream": random.random() < 0.05,
        "tools": [{"type": "function", "function": {"name": name}} for name in random.choice(("", "", "a", "ab", "aa"))],
        "tool_choice": random.choice((None, None, "none", "auto", "required", named)),
    })


def bodies(random_cases: int, seed: int = 13) -> Iterator[str]:
    yield from map(dump, SEEDS)
    yield from BROKEN
    # Mỗi trường của mỗi body mẫu: bỏ đi, và thay bằng vài giá trị sai kiểu.
    for body in SEEDS:
        for index in range(len(list(_spots(body)))):
            for change in (..., None, True, 1, "x", [], {}):
                copy = deepcopy(body)
                holder, key = list(_spots(copy))[index]
                if change is ...:
                    del holder[key]
                else:
                    holder[key] = change
                yield dump(copy)
    random = Random(seed)
    for _ in range(random_cases):
        yield mutate(random)
        yield conversation(random)


# --- So với Python ---------------------------------------------------------------------------------------------------

def answer(client: TestClient, body: str) -> dict[str, Any]:
    response = client.post("/v1/chat/completions", content=body.encode(), headers={"content-type": "application/json"})
    if response.status_code == ACCEPTED:
        return {"error": None, "request": client.app.state.gateway.understood}
    error = response.json()["error"]
    return {"error": {"status": response.status_code, **{key: error[key] for key in ("code", "message", "param") if key in error}}}


def build(random_cases: int, seed: int = 13) -> str:
    client = _client()
    cases = [{"body": body} | answer(client, body) for body in dict.fromkeys(bodies(random_cases, seed))]
    return "[\n" + ",\n".join(json.dumps(case) for case in cases) + "\n]\n"


def cache_golden() -> str:
    """Khóa thật của Python và bản mã có thời gian, IV cố định chỉ dùng cho test."""
    cache = ResponseCache(MemoryCacheStore(), base64.urlsafe_b64encode(bytes(range(32))).decode())
    cases = []
    for body in (*SEEDS[:5], SEEDS[0] | {"model": "a", "temperature": 1, "max_tokens": 17},
                 SEEDS[0] | {"temperature": 1e-7, "messages": [USER | {"content": "Việt <>&\n\u2028"}]},
                 {"model": "auto", "messages": SEEDS[2]["messages"]}, SEEDS[0] | {"max_tokens": 10**30}):
        request = CompletionRequest.model_validate(body)
        messages = [message.chat_message() for message in request.messages]
        options = request.options()
        limit = min((n for n in (request.max_tokens, request.max_completion_tokens) if n is not None), default=None)
        fingerprint = "fp:guard" + (":irt-attempt-timeout=1000" if request.model == "auto" else "")
        key = cache.key("app", "v1", "activation", fingerprint, request.model, request.temperature, messages,
                        max_output_tokens=limit, options=options)
        cases.append({
            "Key": key, "Model": request.model, "Temperature": request.temperature, "MaxTokens": limit,
            "Messages": [{
                "Role": message.role, "Content": message.content, "ToolCallID": message.tool_call_id or "",
                "ToolCalls": [{"ID": call.id, "Name": call.function.name, "Arguments": call.function.arguments}
                              for call in message.tool_calls],
            } for message in messages],
            "Options": {name.title().replace("_", ""): value for name, value in options.body().items()} if options else {},
        })
    response = CachedResponse(answer="Xin chào", source_request_id="req_1", routing=RoutingMetadata(
        selected_model="a", actual_model="a", policy_version="v1", reason="IRT router v3",
    ))
    timestamp = 1_700_000_000
    with patch("os.urandom", return_value=bytes(range(16))):
        token = cache.cipher.encrypt_at_time((cases[0]["Key"] + ":" + response.model_dump_json()).encode(), timestamp)
    reason = RoutingMetadata.model_fields["reason"].annotation
    reasons = next(get_args(arg) for arg in get_args(reason) if get_origin(arg) is Literal)
    return json.dumps({
        "Cases": cases, "Timestamp": timestamp, "Token": token.decode(), "RoutingReasons": reasons,
    }, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="Chỉ so với file đang có, không ghi")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Ghi ra file khác, dùng khi so nhiều ca")
    parser.add_argument("--random", type=int, default=RANDOM_CASES, help="Số ca sinh ngẫu nhiên của mỗi loại")
    parser.add_argument("--seed", type=int, default=13)
    args = parser.parse_args()
    text = build(args.random, args.seed)
    if args.output == OUTPUT:
        path = OUTPUT.with_name("response_cache.json")
        sample = cache_golden()
        if not args.check:
            path.write_text(sample, encoding="utf-8", newline="\n")
        elif not path.is_file() or path.read_text(encoding="utf-8") != sample:
            print("Đã cũ, chạy lại python -m scripts.export_request_golden:", path.name)
            return 1
    if args.check:
        fresh = args.output.is_file() and args.output.read_text(encoding="utf-8") == text
        if not fresh:
            print("Đã cũ, chạy lại python -m scripts.export_request_golden:", args.output.name)
        return int(not fresh)
    args.output.write_text(text, encoding="utf-8", newline="\n")
    print(f"Đã ghi {text.count(chr(10)) - 2} ca vào {args.output}")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
