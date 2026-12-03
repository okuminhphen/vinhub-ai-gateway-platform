import json
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from eval import heldout_rate_preflight as rate
from eval import run_router_pair2_heldout as pair2
from eval.guarded import BudgetedProvider, BudgetLedger
from eval.heldout_dispatch import ProviderPacer
from eval.heldout_runs import PAIR2_SCHEMA, claim, run_attempt, void_run, write_new
from eval.router_pair2_metrics import STRATEGIES
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion
from src.services.prompt_routing import ProviderCallError


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "pending"), [(429, 0), (503, 0), (500, 1)])
async def test_failed_dispatch_reservation(tmp_path, status, pending):
    class Provider:
        async def invoke(self, model, payload):
            raise ProviderCallError("rate_limited" if status == 429 else "server_error", status_code=status)

    ledger = BudgetLedger(tmp_path / "ledger.jsonl", Decimal("1"))
    provider = BudgetedProvider(Provider(), ledger, lambda _: ((Decimal(1), Decimal(1)), 16))
    with pytest.raises(ProviderCallError):
        await provider.invoke("model", json.dumps({"messages": [{"content": "ping"}]}))
    assert ledger.totals()["pending_calls"] == pending
    assert ledger.totals()["settled_usd"] == 0


def fake_clock():
    now = 0
    delays = []

    async def sleep(seconds):
        nonlocal now
        delays.append(seconds)
        now += seconds

    return delays, lambda: now, sleep


@pytest.mark.asyncio
async def test_429_retries_with_header_and_serializes_models_at_same_provider(tmp_path):
    delays, clock, sleep = fake_clock()
    pacer = ProviderPacer({"gemini": 6.5, "openai": .7}, clock=clock, sleep=sleep)
    calls = []

    class Provider:
        async def invoke(self, model, payload):
            calls.append((model, clock()))
            if len(calls) == 1:
                error = ProviderCallError("rate_limited", status_code=429)
                response = httpx.Response(429, headers={"Retry-After": "15"})
                raise error from httpx.HTTPStatusError("test", request=httpx.Request("POST", "https://example.test"),
                                                       response=response)
            return ProviderCompletion("ok", TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2))

    ledger = BudgetLedger(tmp_path / "ledger.jsonl", Decimal(1))
    provider = BudgetedProvider(Provider(), ledger, lambda _: ((Decimal(1), Decimal(1)), 16))
    payload = json.dumps({"messages": [{"content": "ping"}]})
    for model in ("first", "second"):
        async def dispatch():
            return await provider.invoke(model, payload)

        result = await pacer.call("gemini", "strategy", dispatch, timeout_ms=2500, terminal=[])
        assert result.content == "ok"
    assert calls == [("first", 0), ("first", 15), ("second", 21.5)]
    assert pacer.retries == {"strategy": {"gemini": 1}}
    assert ledger.call_entries()[0]["actual"] == "0"
    assert delays == [0, 15, 6.5]


@pytest.mark.asyncio
async def test_429_gets_at_most_five_retries():
    delays, clock, sleep = fake_clock()
    pacer = ProviderPacer({"gemini": 6.5}, clock=clock, sleep=sleep)
    terminal = []

    async def rejected():
        raise ProviderCallError("rate_limited", status_code=429)

    with pytest.raises(ProviderCallError, match="rate_limited"):
        await pacer.call("gemini", "fixed_cheap", rejected, timeout_ms=10, terminal=terminal)
    assert pacer.retries == {"fixed_cheap": {"gemini": 5}}
    assert delays == [0, 6.5, 6.5, 6.5, 8, 16]
    assert len(terminal) == 1


def failed_run(out, *, state, statuses):
    digest, lock_sha = "a" * 64, "b" * 64
    lock = {"synthetic": True}
    path = claim(out, digest, lock, 1, lock_sha=lock_sha)
    BudgetLedger(path / "budget_ledger.jsonl", Decimal("1.00"))
    (path / "progress.jsonl").write_text(
        "".join(json.dumps({"status": status, "quality": 1}) + "\n" for status in statuses), encoding="utf-8",
    )
    write_new(path / "report.json", {"schema": PAIR2_SCHEMA, "test_sha256": digest, "finish_status": state})
    return digest, lock, lock_sha, path


def test_completed_run_cannot_be_voided(tmp_path):
    out = tmp_path / "heldout-final"
    digest, _, _, path = failed_run(out, state="completed", statuses=["correct"] * len(STRATEGIES))
    with pytest.raises(ValueError, match="đã hoàn tất"):
        void_run(out, digest, "fixture")
    assert path.is_dir()


def test_must_keep_lock_after_void(tmp_path):
    out = tmp_path / "heldout-final"
    digest, _, sha, path = failed_run(out, state="budget_stopped", statuses=["correct"])
    receipt = void_run(out, digest, "fixture")
    assert not path.exists()
    metadata = json.loads(receipt.read_bytes())
    assert metadata["candidate_lock_sha256"] == sha
    assert metadata["measurements"] == 1 and metadata["expected_measurements"] == len(STRATEGIES)
    assert not {"correct", "quality", "metrics", "strategy"}.intersection(metadata)
    with pytest.raises(ValueError, match="đúng SHA"):
        run_attempt(out, digest, "c" * 64)


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_at_quota", [False, True])
async def test_report_links_void_and_attempt_two(tmp_path, monkeypatch, stop_at_quota):
    from eval.heldout_dispatch import DailyQuotaError

    out = tmp_path / "heldout-final"
    digest, lock, sha, _ = failed_run(out, state="provider_error", statuses=["provider_error"])
    receipt = void_run(out, digest, "fixture")
    target = claim(out, digest, lock, 1, lock_sha=sha)

    @asynccontextmanager
    async def fake_client(_):
        yield object()

    async def evaluate(row, index, strategy, *_args, **_kwargs):
        if stop_at_quota and strategy == "fixed_strong":
            raise DailyQuotaError("openai")
        return {
            "case_number": index, "strategy": strategy, "status": "correct", "usd": ".001", "router_usd": "0",
            "latency_ms": 10, "router_ms": 0, "selected_strong": False, "error_retry_usd": "0", "pending_usd": "0",
        }

    monkeypatch.setattr(pair2, "_make_openai_client", fake_client)
    monkeypatch.setattr(pair2, "_live_provider", lambda _: None)
    monkeypatch.setattr(pair2, "evaluate", evaluate)
    lock["families"] = {}
    assert await pair2.run([{}], lock, tmp_path, target, Decimal("1"), {"gemini": 6.5, "openai": .7}) == int(stop_at_quota)
    report = json.loads((target / "report.json").read_bytes())
    assert report["attempt"] == 2
    assert report["void_record"] == receipt.as_posix()
    assert report["generation_mode"] == "shared_per_case_model"
    assert report["finish_status"] == ("daily_quota_stopped" if stop_at_quota else "completed")
    if stop_at_quota:
        assert report["stop_reason"] == "hết hạn mức ngày"
        assert report["measurements"] == 1
    assert report["overhead"]["retry_counts"]["fixed_cheap"] == {"gemini": 0, "openai": 0}


@pytest.mark.asyncio
async def test_rate_probe_reads_only_numeric_quota_and_stops_on_429(tmp_path, monkeypatch):
    models = [rate.ProbeModel("gemini", "model", (Decimal(".3"), Decimal("2.5")), "chat"),
              rate.ProbeModel("openai", "model2", (Decimal("2.5"), Decimal("15")), "chat")]
    seen = []

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **options):
            seen.append(url)
            assert options["json"]["contents"][0]["parts"][0]["text"] == rate.PROBE_TEXT
            return httpx.Response(429, headers={"x-ratelimit-remaining-requests-day": "1", "x-other": "private"})

    monkeypatch.setattr(rate, "probe_models", lambda _: models)
    monkeypatch.setattr(rate.httpx, "AsyncClient", lambda **_: Client())
    ledger = BudgetLedger(tmp_path / "probe.jsonl", Decimal(".02"))
    report = await rate.rate_preflight({}, "a" * 64, SimpleNamespace(gemini_api_key="fixture"), ledger, 100, 0)
    assert len(seen) == 1 and report["passed"] is False
    assert report["probes"][0]["limits"] == {"remaining_requests_today": 1}
    assert report["insufficient_daily_quota"] == ["model", "gemini"]
    assert report["ledger"]["committed_usd"] == "0"
@pytest.mark.asyncio
@pytest.mark.parametrize("error_body,seconds", [
    ({"error": {"status": "RESOURCE_EXHAUSTED", "details": [
        {"violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}]}}, "1"),
    ({}, "121"),
    ({"error": {"details": [{"retryDelay": "180s"}]}}, "1"),
])
async def test_daily_429_does_not_retry_or_sleep(error_body, seconds):
    from eval.heldout_dispatch import DailyQuotaError

    delays, clock, sleep = fake_clock()
    pacer = ProviderPacer({"gemini": 6.5}, clock=clock, sleep=sleep)
    terminal = []
    attempts = 0

    async def dispatch():
        nonlocal attempts
        attempts += 1
        request = httpx.Request("POST", "https://example.test")
        response = httpx.Response(429, headers={"Retry-After": seconds}, json=error_body, request=request)
        raise ProviderCallError("rate_limited", status_code=429) from httpx.HTTPStatusError(
            "fixture", request=request, response=response)

    with pytest.raises(DailyQuotaError):
        await pacer.call("gemini", "fixed_cheap", dispatch, timeout_ms=10, terminal=terminal)
    assert attempts == 1 and not any(delays) and pacer.retries == {}
    assert len(terminal) == 1


def test_quota_stopped_lap_is_voidable_at_zero_measurements(tmp_path):
    out = tmp_path / "heldout-final"
    digest, _, _, _ = failed_run(out, state="daily_quota_stopped", statuses=[])
    receipt = json.loads(void_run(out, digest, "hết hạn mức ngày").read_bytes())
    assert receipt["measurements"] == 0 and receipt["daily_quota_stopped"] is True

def test_shared_quota_uses_four_tool_turns_retry_reserve_and_eighty_percent():
    models = [rate.ProbeModel(vendor, model, (Decimal(1), Decimal(1)), "chat") for vendor, model in
              (("gemini", "cheap"), ("openai", "strong"), ("openai", "nano"), ("openai", "luna"), ("openai", "embed"))]
    probe = {"provider": "gemini", "model": "cheap", "latency_s": .1,
             "limits": {"remaining_requests_today": 137}}
    estimate = rate.estimate_load(100, 0, {"gemini": 6.5, "openai": .7}, [probe], models)
    assert estimate["provider_calls"]["gemini"] == {
        "min": 100, "max_without_retries": 100, "retry_reserve": 10, "max_with_retry_reserve": 110,
    }
    assert rate.quota_plan([probe], estimate, {"gemini": 500}, {}) == (["cheap", "gemini"], [], {"gemini": 109})
    probe["limits"]["remaining_requests_today"] = 138
    assert rate.quota_plan([probe], estimate, {"gemini": 500}, {}) == ([], [], {"gemini": 110})
    estimate = rate.estimate_load(100, 100, {"gemini": 6.5, "openai": .7}, [], models)
    assert estimate["provider_calls"]["gemini"]["max_with_retry_reserve"] == 440
    assert estimate["provider_calls"]["openai"]["max_with_retry_reserve"] == 770
    assert rate.quota_plan([], estimate, {"gemini": 500}, {}) == (["gemini"], ["gemini"], {})


def test_gemini_quota_reset_uses_pacific_midnight_converted_to_vietnam():
    from datetime import UTC, datetime

    assert rate.gemini_reset_vietnam(datetime(2026, 12, 3, 8, tzinfo=UTC)) == "2026-12-04T15:00:00+07:00"
    assert rate.gemini_reset_vietnam(datetime(2026, 7, 3, 8, tzinfo=UTC)) == "2026-07-04T14:00:00+07:00"
