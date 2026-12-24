"""Ghi lại request mà Gateway Python gửi cho từng hãng model, làm mẫu chuẩn cho Gateway Go (FR-013-13).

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
import sys
from pathlib import Path
from typing import Any

# Nạp trước LiteLLM: module này tắt bước tải bảng giá từ mạng của LiteLLM.
from src.services.litellm_provider import LiteLLMProvider, ModelBinding
from src.services.prompt_routing import ProviderCallError
from tests.contract.mock_upstream import Call, MockUpstream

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


def render() -> dict[str, str]:
    """Nội dung từng file mẫu theo tên file."""
    import litellm

    from tests.contract.python_gateway import redirect_providers

    litellm.suppress_debug_info = True
    with MockUpstream() as upstream:
        redirect_providers(upstream.url)
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            captured = runner.run(_capture(upstream))
    return {
        f"{vendor}.json": json.dumps(cases, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
        for vendor, cases in captured.items()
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
