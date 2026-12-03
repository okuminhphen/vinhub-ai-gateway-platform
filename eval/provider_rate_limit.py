"""Metadata lỗi giới hạn tốc độ dùng trong các lượt eval có ngân sách."""

import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import isfinite


def rate_limit_details(error: Exception) -> dict[str, str | float | None]:
    response = getattr(error, "response", None)
    if (getattr(error, "status_code", None) or getattr(response, "status_code", None)) != 429:
        return {}
    body = getattr(error, "body", None)
    payload = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(payload, dict):
        payload = {}
    details = {}
    for key in ("code", "type"):
        value = payload.get(key)
        if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", value):
            details[key] = value
    header = getattr(response, "headers", {}).get("Retry-After")
    if header:
        try:
            delay = float(header)
        except ValueError:
            try:
                moment = parsedate_to_datetime(header)
                if moment.tzinfo is None:
                    moment = moment.replace(tzinfo=UTC)
                delay = max(0.0, (moment - datetime.now(UTC)).total_seconds())
            except (ValueError, OverflowError, TypeError):
                delay = -1
        if isfinite(delay) and delay >= 0:
            details["retry_after_seconds"] = delay
    quota = response_quota_details(response)
    if quota.get("daily_quota"):
        details["daily_quota"] = True
    if "retry_after_seconds" in quota:
        details["retry_after_seconds"] = max(quota["retry_after_seconds"], details.get("retry_after_seconds", 0))
    return details


def response_quota_details(response) -> dict:
    """Chỉ trả metadata quota có cấu trúc từ HTTP 429."""
    try:
        body = response.json()
    except (AttributeError, ValueError):
        return {}
    if not isinstance(body, dict) or not isinstance(error := body.get("error"), dict):
        return {}
    rpc_details = error.get("details")
    if not isinstance(rpc_details, list):
        return {}
    result = {}
    for detail in rpc_details:
        if not isinstance(detail, dict):
            continue
        violations = detail.get("violations")
        if isinstance(violations, list) and any(
            "perday" in str(item.get("quotaId", "")).lower() for item in violations if isinstance(item, dict)
        ):
            result["daily_quota"] = True
        delay = detail.get("retryDelay")
        if isinstance(delay, str) and re.fullmatch(r"\d{1,10}(?:\.\d{1,9})?s", delay):
            result["retry_after_seconds"] = max(float(delay[:-1]), result.get("retry_after_seconds", 0))
    return result


def quota_exhausted(details: dict) -> bool:
    return "insufficient_quota" in (details.get("code"), details.get("type"))
