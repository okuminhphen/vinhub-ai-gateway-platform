"""Probe Pair 2 models with synthetic input and estimate dispatches without opening test data."""

import argparse
import asyncio
import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
from pathlib import Path
from time import monotonic

import httpx

from eval.fit_router_v2 import EMBED_PRICE
from eval.guarded import BudgetLedger, max_cost
from eval.heldout_dispatch import MIN_PAUSE_S
from eval.heldout_runs import write_new
from eval.register_pilot_apps import PILOT_APPS
from eval.router_pair2 import MODELS, candidate_lock
from eval.router_pair2_metrics import STRATEGIES
from eval.run_router_comparison import require_egress_app
from src.config import get_settings
from src.services.active_gateway import ActiveRoutingSettings
from src.services.embedding_classifier import DEFAULT_EMBEDDING_MODEL
from src.services.litellm_provider import GEMINI_ENDPOINT, OPENAI_ENDPOINT, input_token_bound

PROBE_CAP = Decimal(".02")
PREFLIGHT_REPORT = Path("data/pair2-rate-preflight/report.json")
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
    # Mỗi chiến lược có tối đa bốn lượt sinh trên ca tool, ba chiến lược có thêm một lượt phân loại.
    turns = cases + 3 * tool_cases
    count = len(STRATEGIES)
    auxiliary = len(models) - len(MODELS)
    totals = count * turns + auxiliary * cases
    max_generator = (count - 1) * turns
    vendor_max = {"gemini": max_generator, "openai": max_generator + auxiliary * cases}
    model_max = {model.model: max_generator if index < len(MODELS) else cases
                 for index, model in enumerate(models)}
    # Runner hiện tuần tự theo ca/chiến lược. Cộng nhịp Gemini cho kịch bản có nhiều lượt Gemini nhất.
    typical_latency = {vendor: max((p["latency_s"] for p in probes if p["provider"] == vendor), default=0)
                       for vendor in pauses}
    def seconds(gemini_calls, openai_calls):
        return round(gemini_calls * (pauses["gemini"] + typical_latency["gemini"])
                     + openai_calls * (pauses["openai"] + typical_latency["openai"]))

    estimate = {
        "automatic_cases": cases, "tool_cases_ceiling": tool_cases, "strategy_cases": count * cases,
        "min_calls": (count + auxiliary) * cases, "max_calls_without_retries": totals,
        "max_calls_by_provider": vendor_max, "max_calls_by_model": model_max,
        "estimated_seconds": [seconds(cases, (count - 1 + auxiliary) * cases),
                              seconds(max_generator, totals - max_generator)],
    }
    return estimate


def quota_blockers(probes: list[dict], estimate: dict) -> list[str]:
    blockers = []
    for probe in probes:
        limits = probe["limits"]
        daily = limits.get("remaining_requests_today", limits.get("requests_per_day"))
        if daily is not None and daily < estimate["max_calls_by_model"][probe["model"]]:
            blockers.append(probe["model"])
    return blockers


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
    return {"model": model.model, "provider": model.vendor, "http_status": response.status_code,
            "latency_s": latency, "limits": limits}


async def rate_preflight(lock: dict, lock_sha: str, settings, ledger: BudgetLedger,
                         cases: int, tool_cases: int) -> dict:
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
            if status is None or not 200 <= status < 300 or quota_blockers([result], planned):
                break
    estimate = estimate_load(cases, tool_cases, pauses, probes, models)
    blockers = quota_blockers(probes, estimate)
    return {
        "candidate_lock_sha256": lock_sha, "passed": len(probes) == len(models)
        and all(200 <= (item["http_status"] or 0) < 300 for item in probes) and not blockers and not ledger.exhausted,
        "probes": probes, "pause_s": pauses, "estimate": estimate, "insufficient_daily_quota": blockers,
        "ledger": {key: str(value) for key, value in ledger.totals().items()},
    }


def load_preflight(path: Path, sha: str, lock: dict, cases: int, tool_cases: int) -> dict:
    report = json.loads(path.read_bytes())
    if not report["passed"] or report["candidate_lock_sha256"] != sha:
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
    if quota_blockers(report["probes"], estimate_load(cases, tool_cases, pauses, report["probes"], models)):
        raise ValueError("Hạn mức ngày đo được không đủ cho lượt chạy")
    return pauses


def preflight_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--families", required=True, type=Path)
    parser.add_argument("--candidate-lock", required=True, type=Path)
    parser.add_argument("--automatic-cases", required=True, type=int)
    parser.add_argument("--tool-cases", type=int)
    parser.add_argument("--output", default=PREFLIGHT_REPORT, type=Path)
    options = parser.parse_args(argv)
    tool_cases = options.tool_cases if options.tool_cases is not None else options.automatic_cases
    try:
        lock, digest = locked_candidate(options.families, options.candidate_lock)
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
        report = asyncio.run(rate_preflight(lock, digest, settings, ledger, options.automatic_cases, tool_cases))
        write_new(options.output, report)
        print(json.dumps(report, ensure_ascii=False))
        return int(not report["passed"])
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, SystemExit):
        print("Dừng preflight · kiểm tra khóa, số ca, egress, provider hoặc ngân sách probe.")
        return 1
