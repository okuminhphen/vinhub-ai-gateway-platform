"""Probe Pair 2 models with synthetic input and estimate dispatches without opening test data."""

import argparse
import asyncio
import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal
from math import ceil, isfinite
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

import httpx

from eval.fit_router_v2 import EMBED_PRICE
from eval.guarded import BudgetLedger, max_cost
from eval.heldout_dispatch import MIN_PAUSE_S, rate_error
from eval.heldout_runs import write_new
from eval.register_pilot_apps import PILOT_APPS
from eval.router_pair2 import MODELS, candidate_lock
from eval.router_pair2_metrics import STRATEGIES
from eval.run_pilot import MAX_TOOL_TURNS
from eval.run_router_comparison import require_egress_app
from src.core.config import get_settings
from src.gateway.active_gateway import ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import GEMINI_ENDPOINT, OPENAI_ENDPOINT, input_token_bound
from src.gateway.embedding_classifier import DEFAULT_EMBEDDING_MODEL

PROBE_CAP = Decimal(".01")
PREFLIGHT_REPORT = Path("data/pair2-rate-preflight/shared.json")
GENERATION_MODE = "shared_per_case_model"
DEFAULT_DAILY_LIMITS = {"gemini": 500}
PROBE_TEXT = "Say OK."
PROBE_OUTPUT = 16
LIMIT_HEADERS = {
    "requests_per_minute": ("x-ratelimit-limit-requests-minute", "x-ratelimit-limit-requests"),
    "tokens_per_minute": ("x-ratelimit-limit-tokens-minute", "x-ratelimit-limit-tokens"),
    "requests_per_day": ("x-ratelimit-limit-requests-day", "x-ratelimit-limit-requests-daily"),
    "remaining_requests_today": ("x-ratelimit-remaining-requests-day", "x-ratelimit-remaining-requests-daily"),
    "requests_remaining": ("x-ratelimit-remaining-requests",),
    "tokens_remaining": ("x-ratelimit-remaining-tokens",),
}


@dataclass(frozen=True)
class ProbeModel:
    vendor: str
    model: str
    prices: tuple[Decimal, Decimal]
    kind: str
    reasoning: str | None = None


def locked_candidate(families: Path, path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    current = candidate_lock(families)
    if current != json.loads(raw):
        raise ValueError("Ứng viên khác khóa")
    return current, hashlib.sha256(raw).hexdigest()


def probe_models(lock: dict) -> list[ProbeModel]:
    models = [ProbeModel(arm.vendor, lock["generator_models"][key],
                         tuple(map(Decimal, lock["generator_prices"][key])), "chat", arm.reasoning_effort)
              for key, arm in MODELS.items()]
    for profile in (lock["classifier_prod"], lock["families"]["llm_luna"]["config"]):
        models.append(ProbeModel("openai", profile["model"], tuple(map(Decimal, profile["prices"])),
                                 "chat", profile["reasoning_effort"]))
    if lock["families"]["embedding_best"]["config"]["kind"] == "knn":
        models.append(ProbeModel("openai", DEFAULT_EMBEDDING_MODEL, (EMBED_PRICE, Decimal(0)), "embedding"))
    return models


def estimate_load(cases: int, tool_cases: int, pauses: dict, probes: list[dict],
                  models: list[ProbeModel]) -> dict:
    if not 0 <= tool_cases <= cases or cases <= 0:
        raise ValueError("Số ca tool phải nằm trong số ca tự động dương")
    # Một chuỗi sinh cho mỗi model, tối đa bốn lượt trên ca tool. Router vẫn chạy riêng.
    turns = cases + (MAX_TOOL_TURNS - 1) * tool_cases
    count = len(STRATEGIES)
    vendor_min = {vendor: 0 for vendor in pauses}
    vendor_max = vendor_min.copy()
    model_max = {}
    for index, model in enumerate(models):
        vendor_min[model.vendor] += cases
        model_max[model.model] = turns if index < len(MODELS) else cases
        vendor_max[model.vendor] += model_max[model.model]
    # Dự phòng theo số lượt không retry. Runner chặn tại trần 80% nếu retry vượt dự kiến.
    reserves = {vendor: ceil(maximum / 10) for vendor, maximum in vendor_max.items()}
    estimates = {
        vendor: {"min": vendor_min[vendor], "max_without_retries": maximum,
                 "retry_reserve": reserves[vendor], "max_with_retry_reserve": maximum + reserves[vendor]}
        for vendor, maximum in vendor_max.items()
    }
    typical_latency = {vendor: max((p["latency_s"] for p in probes if p["provider"] == vendor), default=0)
                       for vendor in pauses}

    def seconds(counts):
        return round(sum(number * (pauses[vendor] + typical_latency[vendor]) for vendor, number in counts.items()))

    return {
        "automatic_cases": cases, "tool_cases_ceiling": tool_cases, "strategy_cases": count * cases,
        "min_calls": sum(vendor_min.values()), "max_calls_without_retries": sum(vendor_max.values()),
        "max_calls_by_provider": vendor_max, "max_calls_by_model": model_max,
        "provider_calls": estimates, "estimated_seconds": [seconds(vendor_min), seconds(vendor_max)],
    }


def quota_plan(probes: list[dict], estimate: dict, daily_limits: dict, remaining: dict) -> tuple[list, list, dict]:
    blockers, unknown, caps = [], [], {}
    # Nếu hạn mức đã biết cũng nhỏ hơn nhu cầu thì báo ngay dù header số dư còn thiếu.
    for provider, limit in daily_limits.items():
        if estimate["provider_calls"][provider]["max_with_retry_reserve"] > limit * 4 // 5:
            blockers.append(provider)
        if provider in remaining:
            used_for_probes = sum(probe["provider"] == provider for probe in probes)
            caps[provider] = max(0, min(remaining[provider], limit) - used_for_probes) * 4 // 5
        elif provider not in {probe["provider"] for probe in probes if "remaining_requests_today" in probe["limits"]}:
            unknown.append(provider)
    for probe in probes:
        limits = probe["limits"]
        model_max = estimate["max_calls_by_model"][probe["model"]]
        daily = limits.get("remaining_requests_today", limits.get("requests_per_day"))
        if daily is not None and model_max + ceil(model_max / 10) > daily * 4 // 5:
            blockers.append(probe["model"])
        if probe["provider"] == "gemini" and "remaining_requests_today" in limits:
            cap = min(limits["remaining_requests_today"], daily_limits.get("gemini", float("inf"))) * 4 // 5
            caps["gemini"] = min(caps.get("gemini", cap), cap)
    for provider, cap in caps.items():
        if estimate["provider_calls"][provider]["max_with_retry_reserve"] > cap and provider not in blockers:
            blockers.append(provider)
    return blockers, unknown, caps


def provider_counts(items: list[str], defaults: dict, *, allow_zero: bool = False) -> dict:
    counts = defaults.copy()
    for item in items:
        provider, _, count = item.partition("=")
        if provider not in MIN_PAUSE_S or not count.isascii() or not count.isdecimal():
            raise ValueError("Hạn mức phải có dạng gemini=500 hoặc openai=500")
        if not allow_zero and int(count) == 0:
            raise ValueError("Hạn mức ngày phải dương")
        counts[provider] = int(count)
    return counts


def gemini_reset_vietnam(now: datetime | None = None) -> str:
    pacific = ZoneInfo("America/Los_Angeles")
    tomorrow = (now or datetime.now(UTC)).astimezone(pacific).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(), pacific).astimezone(timezone(timedelta(hours=7))).isoformat()


async def probe(client: httpx.AsyncClient, settings, model: ProbeModel, ledger: BudgetLedger) -> dict:
    messages = [{"role": "user", "content": PROBE_TEXT}]
    cap = 0 if model.kind == "embedding" else PROBE_OUTPUT
    if model.vendor == "gemini":
        url = f"{GEMINI_ENDPOINT}/models/{model.model}:generateContent"
        headers = {"x-goog-api-key": settings.gemini_api_key}
        body = {"contents": [{"role": "user", "parts": [{"text": PROBE_TEXT}]}],
                "generationConfig": {"maxOutputTokens": cap, "thinkingConfig": {"thinkingLevel": "minimal"}}}
    else:
        headers = {"Authorization": f"Bearer {settings.openai_api_key}"}
        if model.kind == "embedding":
            url, body = f"{OPENAI_ENDPOINT}/embeddings", {"model": model.model, "input": PROBE_TEXT}
        else:
            url = f"{OPENAI_ENDPOINT}/chat/completions"
            body = {"model": model.model, "messages": messages, "max_completion_tokens": cap,
                    "reasoning_effort": model.reasoning}
    call = ledger.reserve(max_cost(input_token_bound(messages), cap, model.prices),
                          kind="rate_probe", model=model.model, provider=model.vendor)
    started = monotonic()
    try:
        response = await client.post(url, headers=headers, json=body)
    except httpx.HTTPError:
        return {"model": model.model, "provider": model.vendor, "http_status": None,
                "latency_s": round(monotonic() - started, 3), "limits": {}}
    latency = round(monotonic() - started, 3)
    limits = {}
    for key, names in LIMIT_HEADERS.items():
        for name in names:
            header = response.headers.get(name, "")
            if header.isascii() and header.isdecimal() and len(header) <= 12:
                limits[key] = int(header)
                break
    usage = {}
    try:
        data = response.json()
        if model.vendor == "gemini":
            raw = data.get("usageMetadata") or {}
            if "promptTokenCount" in raw:
                usage = {"input_tokens": raw["promptTokenCount"],
                         "output_tokens": max(0, raw.get("totalTokenCount", 0) - raw["promptTokenCount"])}
        else:
            raw = data.get("usage") or {}
            if "prompt_tokens" in raw:
                usage = {"input_tokens": raw["prompt_tokens"], "output_tokens": raw.get("completion_tokens", 0)}
    except (ValueError, AttributeError, TypeError):
        pass
    if usage and all(type(value) is int and value >= 0 for value in usage.values()):
        ledger.settle(call, max_cost(usage["input_tokens"], usage["output_tokens"], model.prices))
    elif response.status_code in (429, 503):
        ledger.settle(call, Decimal(0))
    result = {"model": model.model, "provider": model.vendor, "http_status": response.status_code,
              "latency_s": latency, "limits": limits}
    if response.status_code == 429:
        error = httpx.HTTPStatusError("probe rejected", request=httpx.Request("POST", url), response=response)
        daily, delay = rate_error(error)
        result.update(daily_quota=daily, retry_after_seconds=delay)
        if daily and model.vendor == "gemini":
            result["reset_vietnam"] = gemini_reset_vietnam()
    return result


async def rate_preflight(lock: dict, lock_sha: str, settings, ledger: BudgetLedger,
                         cases: int, tool_cases: int, daily_limits: dict | None = None,
                         remaining: dict | None = None) -> dict:
    daily_limits = DEFAULT_DAILY_LIMITS if daily_limits is None else daily_limits
    remaining = remaining or {}
    probes = []
    pauses = {**MIN_PAUSE_S}
    for arm in MODELS.values():
        pauses[arm.vendor] = max(pauses[arm.vendor], arm.pause_s)
    models = probe_models(lock)
    planned = estimate_load(cases, tool_cases, pauses, [], models)
    async with httpx.AsyncClient(timeout=20, trust_env=False, follow_redirects=False) as client:
        for model in models:
            if ledger.exhausted:
                break
            if any(item["provider"] == model.vendor for item in probes):
                await asyncio.sleep(pauses[model.vendor])
            result = await probe(client, settings, model, ledger)
            probes.append(result)
            rpm = result["limits"].get("requests_per_minute")
            if rpm:
                pauses[model.vendor] = max(pauses[model.vendor], 60 / rpm)
            status = result["http_status"]
            if status is None or not 200 <= status < 300 or quota_plan(probes, planned, daily_limits, remaining)[0]:
                break
    estimate = estimate_load(cases, tool_cases, pauses, probes, models)
    blockers, unknown, caps = quota_plan(probes, estimate, daily_limits, remaining)
    return {
        "generation_mode": GENERATION_MODE, "daily_limits": daily_limits, "reported_remaining": remaining,
        "daily_call_caps": caps, "unknown_daily_remaining": unknown,
        "candidate_lock_sha256": lock_sha, "passed": len(probes) == len(models)
        and all(200 <= (item["http_status"] or 0) < 300 for item in probes)
        and not blockers and not unknown and not ledger.exhausted,
        "probes": probes, "pause_s": pauses, "estimate": estimate, "insufficient_daily_quota": blockers,
        "ledger": {key: str(value) for key, value in ledger.totals().items()},
    }


def load_preflight(path: Path, sha: str, lock: dict, cases: int | None = None,
                   tool_cases: int | None = None) -> tuple[dict, dict]:
    report = json.loads(path.read_bytes())
    if (not report["passed"] or report["candidate_lock_sha256"] != sha
            or report.get("generation_mode") != GENERATION_MODE):
        raise ValueError("Cần preflight đạt cho cùng SHA khóa")
    models = probe_models(lock)
    if [(p["provider"], p["model"]) for p in report["probes"]] != [(m.vendor, m.model) for m in models]:
        raise ValueError("Preflight thiếu probe cho model trong khóa")
    if not all(200 <= (item["http_status"] or 0) < 300 for item in report["probes"]):
        raise ValueError("Preflight có probe không thành công")
    measured = {vendor: report["pause_s"][vendor] for vendor in MIN_PAUSE_S}
    if any(not isfinite(value) or value <= 0 for value in measured.values()):
        raise ValueError("Nhịp đo trong preflight không hợp lệ")
    pauses = {vendor: max(MIN_PAUSE_S[vendor], measured[vendor]) for vendor in MIN_PAUSE_S}
    cases = report["estimate"]["automatic_cases"] if cases is None else cases
    tool_cases = report["estimate"]["tool_cases_ceiling"] if tool_cases is None else tool_cases
    estimate = estimate_load(cases, tool_cases, pauses, report["probes"], models)
    blockers, unknown, caps = quota_plan(report["probes"], estimate, report["daily_limits"], report["reported_remaining"])
    if blockers or unknown:
        raise ValueError("Hạn mức ngày đo được không đủ hoặc chưa được xác minh")
    return pauses, caps


def preflight_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--automatic-cases", required=True, type=int)
    parser.add_argument("--tool-cases", type=int)
    parser.add_argument("--provider-daily-limit", action="append", default=[])
    parser.add_argument("--provider-daily-remaining", action="append", default=[])
    parser.add_argument("--output", default=PREFLIGHT_REPORT, type=Path)
    options = parser.parse_args(argv)
    tool_cases = options.tool_cases if options.tool_cases is not None else options.automatic_cases
    try:
        lock, digest = locked_candidate(options.families, options.candidate_lock)
        daily_limits = provider_counts(options.provider_daily_limit, DEFAULT_DAILY_LIMITS)
        remaining = provider_counts(options.provider_daily_remaining, {}, allow_zero=True)
        if any(provider not in daily_limits or left > daily_limits[provider] for provider, left in remaining.items()):
            raise ValueError("Số dư ngày phải nằm trong hạn mức đã khai báo")
        estimate_load(options.automatic_cases, tool_cases, MIN_PAUSE_S, [], probe_models(lock))
        if not options.output.resolve().is_relative_to(Path("data").resolve()):
            raise ValueError("Chỉ lưu preflight dưới data/ của worktree")
        settings, active = get_settings(), ActiveRoutingSettings()
        for app in PILOT_APPS:
            require_egress_app(app, settings, active)
        if not settings.openai_api_key.strip() or not settings.gemini_api_key.strip():
            raise ValueError("Thiếu cấu hình provider")
        if options.output.exists():
            raise ValueError("Đã có biên bản preflight tại đường dẫn này")
        ledger = BudgetLedger(options.output.with_suffix(".budget.jsonl"), PROBE_CAP)
        report = asyncio.run(rate_preflight(lock, digest, settings, ledger, options.automatic_cases, tool_cases,
                                            daily_limits, remaining))
        write_new(options.output, report)
        print(json.dumps(report, ensure_ascii=False))
        for item in report["probes"]:
            if item.get("reset_vietnam"):
                print(f"Gemini hết hạn mức ngày · giờ reset dự kiến tại Việt Nam: {item['reset_vietnam']}")
        return int(not report["passed"])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, SystemExit):
        print("Dừng preflight · kiểm tra khóa, số ca, egress, provider hoặc ngân sách probe.")
        return 1
