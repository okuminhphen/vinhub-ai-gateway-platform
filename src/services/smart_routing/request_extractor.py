"""Deterministic Request Metadata Extraction (Section 8).

Extracts token estimates, modalities, tool requirements, structured output needs,
and streaming flags purely from request payloads without any LLM call.
"""

from __future__ import annotations

import math
from typing import Any

from src.models.f02 import ChatMessage
from src.services.smart_routing.contracts import Modality, RequestMetadata

DEFAULT_EXPECTED_OUTPUT_TOKENS = 512


def estimate_tokens(text: str) -> int:
    """Fast deterministic token approximation (~4 chars/token + CJK/word floor)."""
    stripped = text.strip()
    if not stripped:
        return 0
    char_est = math.ceil(len(stripped) / 4)
    word_est = len(stripped.split())
    return max(1, char_est, word_est)


def extract_request_metadata(
    *,
    request_id: str,
    application_id: str,
    messages: list[ChatMessage],
    tools: list[dict[str, Any]] | None = None,
    response_format: dict[str, Any] | None = None,
    max_output_tokens: int | None = None,
    expected_output_tokens: int | None = None,
    stream: bool = False,
    has_images: bool = False,
    has_audio: bool = False,
) -> RequestMetadata:
    total_input = sum(sum(estimate_tokens(text) for text in m.texts()) + 4 for m in messages)
    tool_names: list[str] = []
    if tools:
        for tool in tools:
            fn = tool.get("function") if isinstance(tool, dict) else None
            name = fn.get("name") if isinstance(fn, dict) else tool.get("name") if isinstance(tool, dict) else None
            if name:
                tool_names.append(str(name))
            total_input += estimate_tokens(str(tool))

    # Detect structured output request either via explicit response_format or JSON schema hint
    requires_structured = False
    if isinstance(response_format, dict):
        fmt_type = str(response_format.get("type", "")).lower()
        if fmt_type in {"json_object", "json_schema"}:
            requires_structured = True

    modalities: list[Modality] = ["text"]
    if has_images:
        modalities.append("vision")
    if has_audio:
        modalities.append("audio")

    # Distinguish expected output tokens from upper bound max_output_tokens
    if expected_output_tokens is not None and expected_output_tokens > 0:
        expected_out = expected_output_tokens
    elif max_output_tokens is not None and max_output_tokens > 0:
        expected_out = min(DEFAULT_EXPECTED_OUTPUT_TOKENS, max_output_tokens)
    else:
        expected_out = DEFAULT_EXPECTED_OUTPUT_TOKENS

    return RequestMetadata(
        request_id=request_id,
        application_id=application_id,
        input_tokens=total_input,
        expected_output_tokens=expected_out,
        max_output_tokens=max_output_tokens,
        # Lịch sử có tool call cũng cần model hiểu tool, dù lượt này không gửi tools.
        has_tools=bool(tools) or any(m.tool_calls for m in messages),
        has_images=has_images,
        has_audio=has_audio,
        requires_structured_output=requires_structured,
        requested_modalities=tuple(modalities),
        stream=stream,
        tool_names=tuple(tool_names),
    )
