"""Ghi lại cách Gateway Python gọi từng hãng model, làm mẫu chuẩn cho Gateway Go (FR-013-13).

Mỗi hãng có một file request đã gửi. `openai_replies.json` và `gemini_replies.json` ghi cách Python hiểu từng kiểu câu
trả lời và lỗi.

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


def _with_schemas(**schemas: dict[str, Any]) -> dict[str, Any]:
    return {"messages": [USER], "tools": [
        {"type": "function", "function": {"name": name, "parameters": schema}} for name, schema in schemas.items()
    ]}


def _object(**properties: Any) -> dict[str, Any]:
    return {"type": "object", "properties": properties}


def _call(call_id: str, arguments: str = "{}") -> dict[str, Any]:
    return {"id": call_id, "type": "function", "function": {"name": "get_weather", "arguments": arguments}}


# Gemini có định dạng riêng cho hội thoại, tool và schema nên cần thêm ca.
GEMINI_CASES: dict[str, dict[str, Any]] = {
    "unsigned_tool_calls": {"messages": [USER, {"role": "assistant", "content": None, "tool_calls": [
        _call("call_a"), _call("call_b")]}, *({"role": "tool", "tool_call_id": i, "content": "1"} for i in ("call_a", "call_b"))],
        "tools": [WEATHER]},
    "two_rounds_of_tool_calls": {"messages": [
        USER, {"role": "assistant", "content": None, "tool_calls": [_call("a__thought__c2lnMQ==", '{"city": "Huế", "days": 1.0}')]},
        {"role": "tool", "tool_call_id": "a__thought__c2lnMQ==", "content": "[1, 2]"},
        {"role": "assistant", "content": "Xem tiếp", "tool_calls": [_call("a__thought__c2lnMg==")]},
        {"role": "tool", "tool_call_id": "a__thought__c2lnMg==", "content": " {\"temp\": 31.50, \"note\": null}\n"},
        SYSTEM, USER,
    ], "tools": [WEATHER]},
    "tool_result_shapes": {"messages": [
        USER, {"role": "assistant", "content": None, "tool_calls": [_call(f"call_{i}") for i in range(6)]},
        *({"role": "tool", "tool_call_id": f"call_{i}", "content": content} for i, content in enumerate((
            "", '{"a": ', '{"$ref": "part"}', '{"a": {"$ref": ""}}', "{}", '{"a": [{"b": 1e3}]}'))),
    ]},
    "empty_messages": {"messages": [
        USER, {"role": "assistant", "content": ""}, {"role": "user", "content": ""}, {"role": "user", "content": "Tiếp"}]},
    "schema_types": _with_schemas(
        nullable=_object(
            text={"type": ["string", "null"], "enum": ["a", None], "description": "Mô tả"},
            only={"type": ["string"]}, null={"type": "null"}, nothing={},
            either={"anyOf": [{"type": "string"}, {"type": "null"}, {}], "default": "a", "title": "Tên"},
            nulls={"anyOf": [{"type": "null"}, {"type": "null"}]},
            nested={"type": ["object", "array", "null"], "properties": {"a": {"type": ["integer", "string"]}},
                    "required": ["a"], "items": {"type": "string"}, "minItems": 1, "description": "Lồng nhau"},
        ),
        arrays=_object(
            missing={"type": "array"}, empty={"type": "array", "items": {}},
            deep={"type": "array", "items": {"type": "array", "items": {"properties": {"a": {}}}}, "minItems": 1, "uniqueItems": True},
        ),
        objects=_object(
            free={"type": "object", "additionalProperties": {"type": "string"}}, bare={"properties": {"a": {"type": "string"}}},
            none={"type": "object", "properties": {}, "required": []},
            choice={"oneOf": [{"type": "string"}]}, every={"allOf": [{"type": "string"}], "description": "x"},
        ) | {"required": None, "title": "Tiêu đề", "$schema": "http://json-schema.org/draft-07/schema#"},
        no_type={}, no_properties={"type": "object", "properties": {}},
        formats=_object(
            day={"type": "string", "format": "date"}, time={"type": "string", "format": "date-time"},
            small={"type": "number", "exclusiveMinimum": 0, "maximum": 1.0, "multipleOf": 0.1, "default": 1e-7},
            text={"type": "string", "pattern": "^a", "minLength": 1, "maxLength": 5, "const": "a", "example": "a"},
        ),
    ),
    "schema_tuple": _with_schemas(pair=_object(a={"type": "array", "items": [{"type": "string"}]})),
    "schema_enums": _with_schemas(
        enums=_object(
            text={"type": "string", "enum": ["a", "", "é"]}, whole={"type": "integer", "enum": [1, 2, "03"]},
            big={"type": "integer", "enum": [2**53]}, real={"type": "number", "enum": [1.5]}, flag={"type": "boolean", "enum": [True]},
            mixed={"type": "integer", "enum": [1, "a"]}, untyped={"enum": ["a"]}, none={"type": "integer", "enum": []},
            optional={"type": ["integer", "null"], "enum": [1, 2, None]}, branch={"anyOf": [{"type": "string", "enum": ["a", "b"]}]},
        ),
    ),
    "schema_long_integer_enum": _with_schemas(
        first=_object(a={"type": "integer", "enum": list(range(1000, 1400))}),
        second=_object(b={"type": "string", "enum": ["a" * 401]}),
    ),
    "schema_references": _with_schemas(
        tree={
            "type": "object",
            "properties": {
                "city": {"$ref": "#/$defs/City", "description": "Bị thay"}, "cities": {"type": "array", "items": {"$ref": "#/$defs/City"}},
                "node": {"$ref": "#/$defs/Node"}, "old": {"$ref": "#/definitions/Old"}, "unknown": {"$ref": "#/$defs/Missing"},
                "either": {"anyOf": [{"$ref": "#/$defs/City"}, {"type": "null"}]},
            },
            "$defs": {
                "City": {"type": "object", "properties": {"name": {"type": "string"}, "country": {"$ref": "#/$defs/Country"}}},
                "Country": {"type": "string", "enum": ["vn", "lo"]},
                "Node": {"type": "object", "properties": {"next": {"$ref": "#/$defs/Node"}}},
            },
            "definitions": {"Old": {"type": "integer"}},
        },
        root={"$ref": "#/$defs/A", "$defs": {"A": {"type": "object", "properties": {"a": {"type": "string"}}}}},
    ),
    "schema_of_answer": {"messages": [USER], "response_format": {"type": "json_schema", "json_schema": {
        "name": "answer", "schema": {"$defs": {"A": {"type": ["string", "null"]}}, "properties": {"a": {"$ref": "#/$defs/A"}}}}}},
    "schema_of_answer_missing": {"messages": [USER], "response_format": {"type": "json_schema", "json_schema": {"name": "answer"}}},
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

GEMINI_USAGE = {"promptTokenCount": 20, "candidatesTokenCount": 40, "totalTokenCount": 60}


def _candidate(*parts: Any, finish: Any = "STOP", usage: Any = _UNSET, **extra: Any) -> str:
    candidate = {"index": 0, "content": {"role": "model", "parts": list(parts)}} | ({} if finish is None else {"finishReason": finish})
    body = {"candidates": [candidate], "modelVersion": "synthetic", "responseId": "r1"} | extra
    if usage is not None:
        body["usageMetadata"] = GEMINI_USAGE if usage is _UNSET else usage
    return json.dumps(body, ensure_ascii=False)


def _function(name: Any = "get_weather", args: Any = _UNSET, call_id: str | None = "call_x", signature: str = "") -> dict[str, Any]:
    call = {"name": name, "args": {"city": "Huế", "days": 1.0} if args is _UNSET else args} | ({"id": call_id} if call_id else {})
    return {"functionCall": call} | ({"thoughtSignature": signature} if signature else {})


def _google_failure(status: int, state: str = "SYNTHETIC", message: str = "synthetic upstream detail") -> str:
    return json.dumps({"error": {"code": status, "message": message, "status": state}})


GEMINI_REPLIES: dict[str, tuple[dict[str, Any], int, str | None]] = {
    "text": (CHAT, 200, _candidate({"text": "Trời nắng"})),
    "several_parts": (CHAT, 200, _candidate({"text": "Trời "}, {"text": "nắng", "thoughtSignature": "c2ln"})),
    "thoughts": (CHAT, 200, _candidate({"text": "Nghĩ", "thought": True}, {"text": "Trời nắng"}, usage={
        "promptTokenCount": 20, "candidatesTokenCount": 40, "thoughtsTokenCount": 5, "totalTokenCount": 65})),
    "thoughts_counted_in_answer": (CHAT, 200, _candidate({"text": "Trời nắng"}, usage=GEMINI_USAGE | {"thoughtsTokenCount": 5})),
    "only_thoughts": (CHAT, 200, _candidate({"text": "Nghĩ", "thought": True}, finish="MAX_TOKENS", usage={
        "promptTokenCount": 20, "thoughtsTokenCount": 40, "totalTokenCount": 60})),
    "tool_use_tokens": (CHAT, 200, _candidate({"text": "Trời nắng"}, usage={
        "promptTokenCount": 20, "candidatesTokenCount": 40, "toolUsePromptTokenCount": 7, "totalTokenCount": 67})),
    "cached_tokens": (CHAT, 200, _candidate({"text": "Trời nắng"}, usage=GEMINI_USAGE | {"cachedContentTokenCount": 10})),
    "thinking_tags": (CHAT, 200, _candidate({"text": "<think>a</think>Trời nắng"})),
    "no_finish": (CHAT, 200, _candidate({"text": "Trời nắng"}, finish=None)),
    "cut_by_length": (CHAT, 200, _candidate({"text": "Trời nắng"}, finish="MAX_TOKENS")),
    **{f"finish_{reason.lower()}": (CHAT, 200, _candidate({"text": "Trời nắng"}, finish=reason)) for reason in (
        "SAFETY", "RECITATION", "LANGUAGE", "OTHER", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "SYNTHETIC")},
    "malformed_function_call": (CALLING, 200, _candidate(finish="MALFORMED_FUNCTION_CALL")),
    "no_parts": (CHAT, 200, json.dumps({"candidates": [{"content": {"role": "model"}, "finishReason": "MAX_TOKENS"}],
                                        "usageMetadata": GEMINI_USAGE})),
    "no_content": (CHAT, 200, json.dumps({"candidates": [{"finishReason": "STOP"}], "usageMetadata": GEMINI_USAGE})),
    "empty_candidate": (CHAT, 200, json.dumps({"candidates": [{"index": 0}], "usageMetadata": GEMINI_USAGE})),
    "no_candidates": (CHAT, 200, json.dumps({"usageMetadata": GEMINI_USAGE})),
    "prompt_blocked": (CHAT, 200, json.dumps({"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {
        "promptTokenCount": 20, "totalTokenCount": 20}})),
    "no_usage": (CHAT, 200, _candidate({"text": "Trời nắng"}, usage=None)),
    "not_json": (CHAT, 200, "<html>synthetic</html>"),
    "json_array": (CHAT, 200, "[]"),
    "tool_call": (CALLING, 200, _candidate(_function())),
    "signed_tool_call": (CALLING, 200, _candidate(_function(signature="c2lnbmF0dXJl"), _function("get_time", {}, "call_y"))),
    "tool_call_with_text": (CALLING, 200, _candidate({"text": "Để tôi xem"}, _function())),
    "tool_call_without_id": (CALLING, 200, _candidate(_function(call_id=None))),
    "tool_call_cut_by_length": (CALLING, 200, _candidate(_function(), finish="MAX_TOKENS")),
    "tool_call_not_requested": (CHAT, 200, _candidate(_function())),
    "tool_call_bad_name": (CALLING, 200, _candidate(_function("get weather"))),
    "json_fenced": (JSON_ANSWER, 200, _candidate({"text": '```json\n{"temp": 31}\n```'})),
    **{f"status_{status}": (CHAT, status, _google_failure(status)) for status in (
        400, 401, 402, 403, 404, 408, 429, 500, 502, 503, 504)},
    "status_400_bad_key": (CHAT, 400, _google_failure(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key.")),
    "status_400_blocked": (CHAT, 400, _google_failure(400, "INVALID_ARGUMENT", "The response was blocked.")),
    "status_429_quota": (CHAT, 429, _google_failure(429, "RESOURCE_EXHAUSTED", "Quota exceeded for metric")),
    "status_500_text": (CHAT, 500, "synthetic"),
    "status_503_overloaded": (CHAT, 503, _google_failure(503, "UNAVAILABLE", "The model is overloaded.")),
    "connection_closed": (CHAT, 200, None),
}
REPLIES = {
    "openai_replies": ("openai", "gpt-6.2-sol", OPENAI_REPLIES),
    "gemini_replies": ("gemini", "gemini-4-hydrogen", GEMINI_REPLIES),
}


def cases_for(vendor: str) -> dict[str, dict[str, Any]]:
    return CASES | GEMINI_CASES if vendor == "gemini" else CASES


def _request(call: Call) -> dict[str, Any]:
    headers = {
        name: value.replace(API_KEY, "<key>") for name, value in sorted(call.headers.items())
        if name not in LIBRARY_HEADERS and not name.startswith("x-stainless-")
    }
    return {"path": call.path.removeprefix(f"/{call.vendor}"), "headers": headers, "body": _sorted(call.body)}


def _sorted(body: Any) -> Any:
    """LiteLLM ghép vài object từ set nên thứ tự khóa đổi theo từng lần chạy."""
    return json.loads(json.dumps(body, sort_keys=True))


async def _capture(upstream: MockUpstream) -> dict[str, list[dict[str, Any]]]:
    captured: dict[str, list[dict[str, Any]]] = {}
    for vendor, models in MODELS.items():
        captured[vendor] = []
        for model in models:
            provider = LiteLLMProvider({model: ModelBinding(
                vendor=vendor, model_name=model, api_key=API_KEY, max_output_tokens=MAX_OUTPUT_TOKENS,
                timeout_seconds=30, max_input_tokens=100_000,
            )})
            for name, payload in cases_for(vendor).items():
                upstream.reset()
                try:
                    await provider.invoke(model, json.dumps(payload, ensure_ascii=False))
                except Exception:  # noqa: BLE001 - LiteLLM hỏng theo nhiều kiểu khi chưa kịp gửi: `request` là null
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
            {"id": call.id if re.fullmatch(r"call_[a-z](__thought__.*)?", call.id) else "<generated>",
             "name": call.function.name, "arguments": call.function.arguments}
            for call in completion.tool_calls
        ],
    }


def _tokens(usage: Any) -> list[int] | None:
    return [usage.prompt_tokens, usage.completion_tokens] if usage is not None else None


async def _capture_replies(upstream: MockUpstream, vendor: Any, model: str, replies: Any) -> list[dict[str, Any]]:
    rows = []
    provider = LiteLLMProvider({model: ModelBinding(
        vendor=vendor, model_name=model, api_key=API_KEY, max_output_tokens=MAX_OUTPUT_TOKENS,
        timeout_seconds=30, max_input_tokens=100_000,
    )})
    for name, (payload, status, body) in replies.items():
        upstream.reset()
        upstream.script(model, Reply(drop=True) if body is None else Reply(status=status, raw=body))
        rows.append({
            "case": name, "vendor": vendor, "model": model, "payload": payload, "status": status, "body": body,
            "outcome": await _outcome(provider, model, payload),
        })
        assert len(upstream.calls) == 1, name
    return rows


async def _capture_all(upstream: MockUpstream) -> dict[str, list[dict[str, Any]]]:
    captured = await _capture(upstream)
    for name, reply in REPLIES.items():
        captured[name] = await _capture_replies(upstream, *reply)
    return captured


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
