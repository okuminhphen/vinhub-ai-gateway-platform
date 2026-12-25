"""Ghi lại cách Gateway Python gọi từng hãng model, làm mẫu chuẩn cho Gateway Go (FR-013-13).

Mỗi hãng có một file request đã gửi. `openai_replies.json` ghi cách Python hiểu từng kiểu câu trả lời và lỗi.

Chạy từ thư mục gốc của repo:

    python -m scripts.export_provider_golden           # sinh lại file mẫu
    python -m scripts.export_provider_golden --check   # báo lỗi nếu file mẫu đã cũ

Request đi qua đúng `LiteLLMProvider` và LiteLLM thật tới máy chủ giả trên máy. Script không gọi hãng nào.
Đổi `litellm_provider.py` hoặc nâng phiên bản LiteLLM thì chạy lại và xem phần khác biệt.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

# Nạp trước LiteLLM: module này tắt bước tải bảng giá từ mạng của LiteLLM.
from src.services.litellm_provider import LiteLLMProvider, ModelBinding
from src.services.prompt_routing import ProviderCallError, ProviderOutputError, ProviderTimeoutError
from tests.contract.mock_upstream import Call, MockUpstream, Reply

OUTPUT = Path(__file__).resolve().parents[1] / "gateway/testdata/golden/providers"
API_KEY = "synthetic-key"
MAX_OUTPUT_TOKENS = 2048
# Các model trong catalog của router (migration 027). Cùng hãng nhưng mỗi dòng model nhận tham số khác nhau.
MODELS = {
    "openai": ("gpt-5.6-luna", "gpt-6.2-sol", "gpt-6.2-astra"),
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5"),
    "deepseek": ("deepseek-v4-flash",),
    "alibaba": ("qwen-flash",),
    "gemini": ("gemini-3.1-flash-lite", "gemini-4-hydrogen", "gemini-4-neon", "gemini-4-carbon"),
}
# Header do thư viện HTTP hoặc SDK tự thêm, không thuộc hợp đồng với hãng.
LIBRARY_HEADERS = {"host", "accept", "accept-encoding", "connection", "content-length", "user-agent"}

SYSTEM = {"role": "system", "content": "Trả lời ngắn gọn."}
USER = {"role": "user", "content": "Thời tiết Hà Nội và Huế hôm nay?"}
WEATHER = {"type": "function", "function": {
    "name": "get_weather", "description": "Xem thời tiết",
    "parameters": {
        "type": "object", "additionalProperties": False, "required": ["city"],
        "properties": {
            "city": {"type": "string", "description": "Tên thành phố"},
            "days": {"type": ["integer", "null"], "minimum": 1},
            "unit": {"type": "string", "enum": ["c", "f"]},
        },
    },
}}
CLOCK = {"type": "function", "function": {"name": "get_time"}}
STRICT = {"type": "function", "function": WEATHER["function"] | {"strict": True}}
# Chữ ký Gemini được gửi kèm trong ID của tool call.
ASKED = {"role": "assistant", "content": None, "tool_calls": [
    {"id": "call_a__thought__c2lnbmF0dXJl", "type": "function",
     "function": {"name": "get_weather", "arguments": '{"city": "Hà Nội"}'}},
    {"id": "call_b", "type": "function", "function": {"name": "get_weather", "arguments": '{"city": "Huế"}'}},
]}
RESULTS = [
    {"role": "tool", "tool_call_id": "call_a__thought__c2lnbmF0dXJl", "content": '{"temp": 31}'},
    {"role": "tool", "tool_call_id": "call_b", "content": "29 độ"},
]
SCHEMA = {"name": "weather", "schema": {
    "type": "object", "additionalProperties": False, "required": ["temp"],
    "properties": {"temp": {"type": "number"}, "note": {"type": "string"}},
}}


def _named(tool: dict[str, Any]) -> dict[str, Any]:
    return {"type": "function", "function": {"name": tool["function"]["name"]}}


CASES: dict[str, dict[str, Any]] = {
    "text": {"messages": [USER]},
    "conversation": {"messages": [SYSTEM, USER, {"role": "assistant", "content": "Bạn cần theo giờ không?"},
                                  {"role": "user", "content": "Có"}]},
    "repeated_roles": {"messages": [USER, {"role": "user", "content": "Trả lời nhanh"}, SYSTEM,
                                    {"role": "assistant", "content": "Chờ chút"},
                                    {"role": "assistant", "content": "Đang xem"}, {"role": "user", "content": "Ừ"}]},
    "temperature": {"messages": [USER], "temperature": 0.3},
    "temperature_zero": {"messages": [USER], "temperature": 0.0},
    "temperature_one": {"messages": [USER], "temperature": 1.0},
    "tools": {"messages": [SYSTEM, USER], "tools": [WEATHER, CLOCK]},
    "tools_strict": {"messages": [USER], "tools": [STRICT]},
    "tools_parallel_off": {"messages": [USER], "tools": [WEATHER], "tool_choice": "auto", "parallel_tool_calls": False},
    "tools_parallel_on": {"messages": [USER], "tools": [WEATHER], "parallel_tool_calls": True},
    "tool_choice_none": {"messages": [USER], "tools": [WEATHER], "tool_choice": "none"},
    "tool_choice_required_one": {"messages": [USER], "tools": [WEATHER], "tool_choice": "required"},
    "tool_choice_required_many": {"messages": [USER], "tools": [WEATHER, CLOCK], "tool_choice": "required"},
    "tool_choice_named": {"messages": [USER], "tools": [WEATHER, CLOCK], "tool_choice": _named(CLOCK)},
    "tool_results": {"messages": [SYSTEM, USER, ASKED, *RESULTS], "tools": [WEATHER]},
    "tool_results_without_tools": {"messages": [USER, ASKED, *RESULTS]},
    "tool_results_then_question": {
        "messages": [USER, ASKED | {"content": "Để tôi xem"}, *RESULTS, {"role": "assistant", "content": "31 và 29 độ"},
                     {"role": "user", "content": "Còn ngày mai?"}],
        "tools": [WEATHER],
    },
    "json_object": {"messages": [USER], "response_format": {"type": "json_object"}},
    "json_object_mentioned": {"messages": [{"role": "user", "content": "Trả về JSON"}],
                              "response_format": {"type": "json_object"}},
    "json_schema": {"messages": [USER], "response_format": {"type": "json_schema", "json_schema": SCHEMA}},
    "json_schema_strict": {"messages": [USER], "response_format": {
        "type": "json_schema", "json_schema": SCHEMA | {"strict": True}}},
    "json_schema_with_tools": {
        "messages": [SYSTEM, USER], "tools": [WEATHER], "tool_choice": "required",
        "response_format": {"type": "json_schema", "json_schema": SCHEMA | {"strict": True}},
    },
}

CHAT = {"messages": [USER]}
CALLING = {"messages": [USER], "tools": [WEATHER, CLOCK]}
JSON_ANSWER = {"messages": [USER], "response_format": {"type": "json_object"}}
USAGE = {"prompt_tokens": 20, "completion_tokens": 40, "total_tokens": 60}
_UNSET: Any = object()


def _answer(content: Any = "Trời nắng", finish: Any = "stop", usage: Any = _UNSET, **message: Any) -> str:
    choice = {"index": 0, "message": {"role": "assistant", "content": content} | message}
    body = {"id": "chatcmpl-1", "object": "chat.completion", "created": 1_800_000_000, "model": "synthetic"}
    if finish is not _UNSET:
        choice["finish_reason"] = finish
    body |= {"choices": [choice], "usage": USAGE if usage is _UNSET else usage}
    return json.dumps(body, ensure_ascii=False)


def _with_choices(choices: Any) -> str:
    return json.dumps({"id": "chatcmpl-1", "model": "synthetic", "choices": choices, "usage": USAGE})


def _tool(name: str = "get_weather", arguments: Any = '{"city": "Huế"}', call_id: str | None = "call_x") -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": arguments}}


def _tools(*calls: dict[str, Any], content: str | None = None, finish: Any = "tool_calls") -> str:
    return _answer(content, finish, tool_calls=list(calls))


def _failure(code: Any = "synthetic", message: str = "synthetic upstream detail", kind: str = "synthetic") -> str:
    return json.dumps({"error": {"message": message, "type": kind, "code": code}})


# Tên ca: (request, mã HTTP, nội dung trả về). Nội dung None nghĩa là hãng ngắt kết nối.
OPENAI_REPLIES: dict[str, tuple[dict[str, Any], int, str | None]] = {
    "text": (CHAT, 200, _answer()),
    "text_cut_by_length": (CHAT, 200, _answer(finish="length")),
    "text_cut_by_filter": (CHAT, 200, _answer(finish="content_filter")),
    "surrounding_spaces": (CHAT, 200, _answer("  Trời nắng \n")),
    "finish_null": (CHAT, 200, _answer(finish=None)),
    "finish_missing": (CHAT, 200, _answer(finish=_UNSET)),
    "finish_max_tokens": (CHAT, 200, _answer(finish="max_tokens")),
    "finish_unknown": (CHAT, 200, _answer(finish="synthetic_reason")),
    "finish_tool_calls_without_calls": (CHAT, 200, _answer(finish="tool_calls")),
    "empty": (CHAT, 200, _answer("")),
    "blank": (CHAT, 200, _answer(" \n\t")),
    "null": (CHAT, 200, _answer(None)),
    "null_cut_by_length": (CHAT, 200, _answer(None, "length")),
    "empty_cut_by_filter": (CHAT, 200, _answer("", "content_filter")),
    "refusal": (CHAT, 200, _answer(None, refusal="Tôi không thể trả lời")),
    "thinking_tags": (CHAT, 200, _answer("<think>Nghĩ một chút</think>\nTrời nắng")),
    "only_thinking_tags": (CHAT, 200, _answer("<think>Nghĩ một chút</think>", "length")),
    "thinking_tags_in_the_middle": (CHAT, 200, _answer("Trời <think>nắng</think>")),
    "reasoning_field": (CHAT, 200, _answer("<think>a</think>Trời nắng", reasoning_content="Nghĩ một chút")),
    "content_parts": (CHAT, 200, _answer([{"type": "text", "text": "Trời nắng"}])),
    "two_choices": (CHAT, 200, _with_choices([
        {"index": 0, "message": {"role": "assistant", "content": "Một"}, "finish_reason": "stop"},
        {"index": 1, "message": {"role": "assistant", "content": "Hai"}, "finish_reason": "stop"},
    ])),
    "no_choices": (CHAT, 200, _with_choices([])),
    "choices_null": (CHAT, 200, _with_choices(None)),
    "choice_without_message": (CHAT, 200, _with_choices([{"index": 0, "finish_reason": "stop"}])),
    "usage_null": (CHAT, 200, _answer(usage=None)),
    "usage_empty": (CHAT, 200, _answer(usage={})),
    "usage_total_differs": (CHAT, 200, _answer(usage={"prompt_tokens": 20, "completion_tokens": 40, "total_tokens": 99})),
    "error_in_answer": (CHAT, 200, _failure()),
    "empty_error_in_answer": (CHAT, 200, json.dumps(json.loads(_answer()) | {"error": {"message": "", "code": None}})),
    "not_json": (CHAT, 200, "<html>synthetic</html>"),
    "json_array": (CHAT, 200, "[]"),
    "no_body": (CHAT, 200, ""),
    "tool_call": (CALLING, 200, _tools(_tool())),
    "tool_call_with_text": (CALLING, 200, _tools(_tool(), content="Để tôi xem")),
    "two_tool_calls": (CALLING, 200, _tools(_tool(), _tool("get_time", "{}", "call_y"))),
    "tool_call_finish_stop": (CALLING, 200, _tools(_tool(), finish="stop")),
    "tool_call_finish_filter": (CALLING, 200, _tools(_tool(), finish="content_filter")),
    "tool_call_cut_after_arguments": (CALLING, 200, _tools(_tool(), finish="length")),
    "tool_call_cut_in_arguments": (CALLING, 200, _tools(_tool(arguments='{"city": "Hu'), finish="length")),
    "tool_call_broken_arguments": (CALLING, 200, _tools(_tool(arguments='{"city": "Hu'))),
    "tool_call_empty_arguments": (CALLING, 200, _tools(_tool("get_time", ""))),
    "tool_call_null_arguments": (CALLING, 200, _tools(_tool("get_time", None))),
    "tool_call_object_arguments": (CALLING, 200, _tools(_tool(arguments={"city": "Huế", "days": 1.0}))),
    "tool_call_without_id": (CALLING, 200, _tools(_tool(call_id=None))),
    "tool_call_empty_id": (CALLING, 200, _tools(_tool(call_id=""))),
    "tool_call_without_name": (CALLING, 200, _tools({"id": "call_x", "type": "function", "function": {"arguments": "{}"}})),
    "tool_call_bad_name": (CALLING, 200, _tools(_tool("get weather"))),
    "tool_call_unknown_name": (CALLING, 200, _tools(_tool("other_tool"))),
    "tool_call_not_requested": (CHAT, 200, _tools(_tool())),
    "tool_call_not_requested_with_text": (CHAT, 200, _tools(_tool(), content="Trời nắng")),
    "tool_calls_empty": (CALLING, 200, _answer(tool_calls=[])),
    "json_fenced": (JSON_ANSWER, 200, _answer('```json\n{"temp": 31}\n```')),
    "json_fenced_upper_case": (JSON_ANSWER, 200, _answer(' ```JSON\n{"temp": 31}\n``` \n')),
    "json_fenced_without_language": (JSON_ANSWER, 200, _answer('```\n[1, 2]```')),
    "json_fenced_broken": (JSON_ANSWER, 200, _answer('```json\n{"temp": \n```')),
    "json_fenced_after_text": (JSON_ANSWER, 200, _answer('Đây:\n```json\n{"temp": 31}\n```')),
    "json_fenced_not_requested": (CHAT, 200, _answer('```json\n{"temp": 31}\n```')),
    **{f"status_{status}": (CHAT, status, _failure(status)) for status in (
        400, 401, 402, 403, 404, 408, 409, 413, 422, 429, 500, 502, 503, 504, 529)},
    "status_429_quota": (CHAT, 429, _failure("insufficient_quota", kind="insufficient_quota")),
    "status_500_text": (CHAT, 500, "synthetic"),
    "status_400_content_policy": (CHAT, 400, _failure("content_policy_violation", kind="invalid_request_error")),
    "status_400_usage_policy": (CHAT, 400, _failure(
        "invalid_prompt", "Invalid prompt: your prompt was flagged as potentially violating our usage policy.")),
    "status_400_cyber_policy": (CHAT, 400, _failure("cyber_policy")),
    "status_400_context_length": (CHAT, 400, _failure(
        "context_length_exceeded", "This model's maximum context length is 8192 tokens.", "invalid_request_error")),
    "status_503_mentions_429": (CHAT, 503, _failure(message="upstream answered 429")),
    "connection_closed": (CHAT, 200, None),
}


def _request(call: Call) -> dict[str, Any]:
    headers = {
        name: value.replace(API_KEY, "<key>") for name, value in sorted(call.headers.items())
        if name not in LIBRARY_HEADERS and not name.startswith("x-stainless-")
    }
    return {"path": call.path.removeprefix(f"/{call.vendor}"), "headers": headers, "body": call.body}


async def _capture(upstream: MockUpstream) -> dict[str, list[dict[str, Any]]]:
    captured: dict[str, list[dict[str, Any]]] = {}
    for vendor, models in MODELS.items():
        captured[vendor] = []
        for model in models:
            provider = LiteLLMProvider({model: ModelBinding(
                vendor=vendor, model_name=model, api_key=API_KEY, max_output_tokens=MAX_OUTPUT_TOKENS,
                timeout_seconds=30, max_input_tokens=100_000,
            )})
            for name, payload in CASES.items():
                upstream.reset()
                try:
                    await provider.invoke(model, json.dumps(payload, ensure_ascii=False))
                except ProviderCallError:
                    # LiteLLM từ chối tham số trước khi gửi: `request` là null.
                    assert not upstream.calls
                captured[vendor].append({
                    "case": name, "model": model, "max_output_tokens": MAX_OUTPUT_TOKENS,
                    "payload": payload, "request": _request(upstream.calls[0]) if upstream.calls else None,
                })
    return captured


async def _outcome(provider: LiteLLMProvider, model: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Kết quả một lượt gọi. `error` theo cách PromptRouter._dispatch xếp loại."""
    try:
        completion = await provider.invoke(model, json.dumps(payload, ensure_ascii=False))
    except (ProviderTimeoutError, ProviderCallError, ProviderOutputError) as error:
        kind = {ProviderTimeoutError: lambda e: "timeout", ProviderCallError: lambda e: e.kind,
                ProviderOutputError: lambda e: e.code}[type(error)](error)
        return {"error": kind, "status": getattr(error, "status_code", None), "usage": _tokens(error.usage)}
    except Exception:  # noqa: BLE001 - Gateway coi mọi ngoại lệ khác là lỗi chưa phân loại
        return {"error": "unknown", "status": None, "usage": None}
    return {
        "content": completion.content, "finish_reason": completion.finish_reason, "usage": _tokens(completion.usage),
        "tool_calls": [
            {"id": call.id if re.fullmatch(r"call_[a-z]", call.id) else "<generated>",
             "name": call.function.name, "arguments": call.function.arguments}
            for call in completion.tool_calls
        ],
    }


def _tokens(usage: Any) -> list[int] | None:
    return [usage.prompt_tokens, usage.completion_tokens] if usage is not None else None


async def _capture_replies(upstream: MockUpstream) -> list[dict[str, Any]]:
    model, rows = "gpt-6.2-sol", []
    provider = LiteLLMProvider({model: ModelBinding(
        vendor="openai", model_name=model, api_key=API_KEY, max_output_tokens=MAX_OUTPUT_TOKENS,
        timeout_seconds=30, max_input_tokens=100_000,
    )})
    for name, (payload, status, body) in OPENAI_REPLIES.items():
        upstream.reset()
        upstream.script(model, Reply(drop=True) if body is None else Reply(status=status, raw=body))
        rows.append({
            "case": name, "vendor": "openai", "model": model, "payload": payload, "status": status, "body": body,
            "outcome": await _outcome(provider, model, payload),
        })
        assert len(upstream.calls) == 1, name
    return rows


async def _capture_all(upstream: MockUpstream) -> dict[str, list[dict[str, Any]]]:
    return await _capture(upstream) | {"openai_replies": await _capture_replies(upstream)}


def render() -> dict[str, str]:
    """Nội dung từng file mẫu theo tên file."""
    import litellm

    from tests.contract.python_gateway import redirect_providers

    litellm.suppress_debug_info = True
    with MockUpstream() as upstream:
        redirect_providers(upstream.url)
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            captured = runner.run(_capture_all(upstream))
    return {
        f"{name}.json": json.dumps(cases, ensure_ascii=False, indent=1) + "\n"
        for name, cases in captured.items()
    }


def outdated(files: dict[str, str]) -> list[str]:
    """Tên các file mẫu thiếu, thừa hoặc khác nội dung vừa sinh."""
    stored = {path.name: path.read_text(encoding="utf-8") for path in OUTPUT.glob("*.json")}
    return sorted(name for name in files.keys() | stored.keys() if files.get(name) != stored.get(name))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="chỉ so với file đang có")
    check = parser.parse_args().check

    from tests.contract.python_gateway import block_egress

    sys.stdout.reconfigure(encoding="utf-8")
    block_egress()
    files = render()
    changed = outdated(files)
    if check:
        if changed:
            print(f"File mẫu đã cũ: {', '.join(changed)}. Chạy: python -m scripts.export_provider_golden")
        return 1 if changed else 0
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in changed:
        path = OUTPUT / name
        if name in files:
            path.write_text(files[name], encoding="utf-8", newline="\n")
        else:
            path.unlink()
    print(f"Đã cập nhật {len(changed)} trên {len(files)} file trong {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
