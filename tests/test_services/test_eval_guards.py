"""Review fixes for the live eval runners: app egress, PII masking, budget ceiling and partial reports."""

import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from openai import AsyncOpenAI

from eval import run_heldout_e2e as e2e
from eval import run_medium_policy as medium
from eval import run_route_quality as quality
from eval.guarded import (
    BudgetedProvider,
    BudgetExceededError,
    BudgetLedger,
    BudgetStateError,
    open_ledger,
)
from eval.outcomes import append_row, read_rows
from src.core.config import Settings
from src.models.observability import TokenUsage
from src.models.routing import ProviderCompletion

EMAIL = "router-fixture@example.test"
SECRET = "sk-syntheticsecret000000"
PROMPT = f'Trả JSON. Liên hệ {EMAIL}, khóa {SECRET}. Trạng thái: "ok".'
ALLOWED, DENIED = "pilot_it_helpdesk", "pilot_cskh"


@pytest.fixture(autouse=True)
def egress(monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", ALLOWED)


def make_case(case_id: str, app_id: str = ALLOWED) -> dict:
    return {"case_id": case_id, "app_id": app_id, "prompt": PROMPT, "difficulty": "medium",
            "domain": "it-helpdesk", "scorer": ("reference", "ok")}


class RateLimitedError(Exception):
    status_code = 429


class FakeProvider:
    """Provider boundary: records payloads, then returns or raises the scripted step."""

    def __init__(self, *steps):
        self.steps = list(steps)
        self.payloads: list[str] = []

    async def invoke(self, model_id, payload):
        self.payloads.append(payload)
        step = self.steps.pop(0) if self.steps else "ok"
        if isinstance(step, Exception):
            raise step
        usage = TokenUsage(prompt_tokens=20, completion_tokens=5, total_tokens=25) if step == "ok" else None
        return ProviderCompletion("ok", usage)


def ledger_at(tmp_path, limit="1") -> BudgetLedger:
    return BudgetLedger(tmp_path / "budget_ledger.jsonl", Decimal(limit))


def generate(tmp_path, provider, cases, ledger, **options):
    return asyncio.run(e2e.generate("mini54", cases, tmp_path / "answers_mini54.jsonl", ledger, 0,
                                    provider=provider, retry_wait=0, **options))


def classifier_client(requests: list, *, statuses: list[int] | None = None) -> AsyncOpenAI:
    statuses = statuses or []

    def respond(request):
        requests.append(request.content.decode())
        status = statuses.pop(0) if statuses else 200
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "synthetic"}})
        content = json.dumps({"task_type": "extraction", "difficulty": "medium", "confidence": 0.9})
        return httpx.Response(200, json={
            "id": "x", "object": "chat.completion", "created": 0, "model": "synthetic",
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
        })

    return AsyncOpenAI(api_key="synthetic-key", max_retries=0,
                       http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))


def label(tmp_path, client, cases, ledger, **options):
    return asyncio.run(quality.label("nano54", tmp_path, ledger, 0, cases, client=client, retry_wait=0, **options))


# ── egress và PII ──


def test_generation_outside_egress_scope_makes_no_call_and_reserves_nothing(tmp_path):
    provider, ledger = FakeProvider(), ledger_at(tmp_path)
    assert generate(tmp_path, provider, [make_case("denied", DENIED)], ledger) == "completed"
    assert provider.payloads == [] and ledger.totals()["calls"] == 0
    assert read_rows(tmp_path / "answers_mini54.jsonl")["denied"]["outcome"] == "egress_denied"


def test_classifier_outside_egress_scope_makes_no_call(tmp_path):
    requests, ledger = [], ledger_at(tmp_path)
    label(tmp_path, classifier_client(requests), [make_case("denied", DENIED)], ledger)
    assert requests == [] and ledger.totals()["calls"] == 0
    assert read_rows(tmp_path / "labels_nano54.jsonl")["denied"]["status"] == "egress_denied"


def test_generation_payload_is_masked_on_first_attempt_and_retry(tmp_path):
    provider = FakeProvider(RateLimitedError(), "ok")
    generate(tmp_path, provider, [make_case("allowed")], ledger_at(tmp_path))
    assert len(provider.payloads) == 2
    for payload in provider.payloads:
        assert EMAIL not in payload and SECRET not in payload
        assert "[EMAIL]" in payload and "[SECRET]" in payload


def test_classifier_payload_is_masked_on_retry(tmp_path):
    requests = []
    label(tmp_path, classifier_client(requests, statuses=[429]), [make_case("allowed")], ledger_at(tmp_path))
    assert len(requests) == 2
    assert all(EMAIL not in body and SECRET not in body and "[EMAIL]" in body for body in requests)


# ── trần ngân sách ──


def one_call_cost(tmp_path) -> Decimal:
    ledger = ledger_at(tmp_path / "probe")
    generate(tmp_path / "probe", FakeProvider("no_usage"), [make_case("probe")], ledger)
    return ledger.totals()["pending_usd"]


def test_call_that_could_pass_the_ceiling_is_not_dispatched(tmp_path):
    reservation = one_call_cost(tmp_path)
    exact = BudgetLedger(tmp_path / "exact.jsonl", reservation)
    provider = FakeProvider("no_usage")
    assert generate(tmp_path / "a", provider, [make_case("one")], exact) == "completed"
    assert len(provider.payloads) == 1 and exact.totals()["committed_usd"] == reservation

    short = BudgetLedger(tmp_path / "short.jsonl", reservation - Decimal("0.000000001"))
    provider = FakeProvider()
    assert generate(tmp_path / "b", provider, [make_case("one")], short) == "budget_stopped"
    assert provider.payloads == []
    assert read_rows(tmp_path / "b" / "answers_mini54.jsonl") == {}  # chưa chạy, không phải lỗi provider


def test_retry_needs_its_own_reservation(tmp_path):
    reservation = one_call_cost(tmp_path)
    ledger = BudgetLedger(tmp_path / "retry.jsonl", reservation)
    provider = FakeProvider(RateLimitedError(), "ok")
    assert generate(tmp_path, provider, [make_case("one")], ledger) == "completed"
    assert len(provider.payloads) == 2 and ledger.totals()["pending_calls"] == 0
    refused, retry = ledger.call_entries()
    assert refused["actual"] == "0" and refused["call_id"] != retry["call_id"]
    assert Decimal(retry["amount"]) == reservation
    rows = read_rows(tmp_path / "answers_mini54.jsonl")
    assert rows["one"]["outcome"] == "success"


def test_classifier_rate_limit_releases_reservation_before_retry(tmp_path):
    requests = []
    probe = ledger_at(tmp_path / "probe")
    label(tmp_path / "probe", classifier_client([], statuses=[429, 429]), [make_case("probe")], probe)
    one = Decimal(probe.call_entries()[0]["amount"])
    ledger = ledger_at(tmp_path / "run", str(one))
    status = label(tmp_path / "run", classifier_client(requests, statuses=[429, 429]), [make_case("one")], ledger)
    assert status == "completed" and len(requests) == 2
    assert ledger.totals()["committed_usd"] == 0
    assert read_rows(tmp_path / "run" / "labels_nano54.jsonl")["one"]["error"] == 429


def test_resume_cannot_raise_the_ceiling(tmp_path):
    open_ledger(tmp_path, Decimal("0.10"))
    with pytest.raises(BudgetStateError, match="không được nâng"):
        open_ledger(tmp_path, Decimal("0.20"))
    assert open_ledger(tmp_path, Decimal("0.05")).limit == Decimal("0.05")
    assert open_ledger(tmp_path, Decimal("0.10")).limit == Decimal("0.10")


def test_actual_cost_above_the_reservation_stops_further_calls(tmp_path):
    class Overrun(FakeProvider):
        async def invoke(self, model_id, payload):
            self.payloads.append(payload)
            usage = TokenUsage(prompt_tokens=100_000, completion_tokens=5, total_tokens=100_005)
            return ProviderCompletion("ok", usage)

    provider, ledger = Overrun(), ledger_at(tmp_path)
    status = generate(tmp_path, provider, [make_case("one"), make_case("two")], ledger)
    assert status == "budget_stopped" and len(provider.payloads) == 1
    assert read_rows(tmp_path / "answers_mini54.jsonl")["one"]["outcome"] == "success"


def test_resume_restores_settled_and_pending_costs(tmp_path):
    reservation = one_call_cost(tmp_path)
    directory = tmp_path / "run"
    first = open_ledger(directory, reservation * Decimal("2.5"))
    generate(directory, FakeProvider("ok", "no_usage"), [make_case("settled"), make_case("pending")], first)
    before = first.totals()
    assert before["pending_calls"] == 1 and before["settled_usd"] > 0

    resumed = open_ledger(directory, reservation * Decimal("2.5"))
    assert resumed.totals() == before
    provider = FakeProvider("no_usage", "no_usage")
    cases = [make_case("settled"), make_case("pending"), make_case("third"), make_case("fourth")]
    assert generate(directory, provider, cases, resumed) == "budget_stopped"
    assert len(provider.payloads) == 1  # chỉ còn chỗ cho một lượt
    assert resumed.totals()["committed_usd"] <= resumed.limit


def test_saved_calls_without_a_ledger_or_a_damaged_ledger_stop_the_run(tmp_path):
    (tmp_path / "answers_mini54.jsonl").write_text('{"case_id": "old"}\n', encoding="utf-8")
    with pytest.raises(BudgetStateError):
        open_ledger(tmp_path, Decimal(1))
    (tmp_path / "budget_ledger.jsonl").write_text('{"event": "reserve"\n', encoding="utf-8")
    with pytest.raises(BudgetStateError):
        open_ledger(tmp_path, Decimal(1)).reserve(Decimal("0.1"))


def test_fallback_dispatch_reserves_separately(tmp_path):
    ledger = ledger_at(tmp_path, "0.001")
    provider = BudgetedProvider(FakeProvider(TimeoutError(), "ok"), ledger, lambda _: ((Decimal(1), Decimal(1)), 500))
    payload = json.dumps({"messages": [{"role": "user", "content": "x"}]})
    with pytest.raises(TimeoutError):
        asyncio.run(provider.invoke("primary", payload))
    with pytest.raises(BudgetExceededError):
        asyncio.run(provider.invoke("fallback", payload))
    assert ledger.exhausted and len(provider.inner.payloads) == 1
    with pytest.raises(BudgetExceededError):  # lượt rẻ hơn cũng không được gửi sau khi đã chạm trần
        ledger.reserve(Decimal("0.000001"))


def test_classifier_budget_stop_leaves_the_case_unrun(tmp_path):
    requests = []
    status = label(tmp_path, classifier_client(requests), [make_case("one")], ledger_at(tmp_path, "0.0000001"))
    assert status == "budget_stopped" and requests == []
    assert read_rows(tmp_path / "labels_nano54.jsonl") == {}


# ── report khi thiếu dòng ──


def test_heldout_report_exports_with_no_result_files(tmp_path):
    report = e2e.compute(tmp_path)
    fixed = report["strategies"]["fixed_strong(mini54)"]
    assert fixed["not_run"] == 64 and fixed["scored_cases"] == 0 and fixed["accuracy_on_scored"] is None
    assert report["strong_only"]["determinable_cases"] == 0


def test_heldout_report_separates_wrong_provider_error_and_not_run(tmp_path):
    ids = [case["case_id"] for case in e2e.heldout_cases()]

    def answer(case_id, outcome="success", passed=True):
        ok = outcome == "success"
        return {"case_id": case_id, "outcome": outcome, "answer_pass": passed if ok else None,
                "error": None if ok else 429, "latency_ms": 10, "prompt_tokens": 10 if ok else None,
                "completion_tokens": 2 if ok else None}

    # Generator mạnh dừng giữa chừng: đúng, sai, 429, rồi không có dòng nào nữa.
    strong = [answer(ids[0]), answer(ids[1], passed=False), answer(ids[2], "provider_error")]
    cheap = [answer(case_id, passed=False) for case_id in ids]
    # Classifier cũng dừng: hai nhãn, một lỗi 429, còn lại thiếu dòng.
    labels = [{"case_id": ids[0], "status": "success", "difficulty": "hard", "task": "x", "cost_usd": "0.1", "latency_ms": 5},
              {"case_id": ids[1], "status": "success", "difficulty": "easy", "task": "x", "cost_usd": "0.1", "latency_ms": 5},
              {"case_id": ids[2], "status": "error", "difficulty": None, "task": None, "cost_usd": None, "error": 429}]
    for name, rows in (("answers_mini54", strong), ("answers_oss120", cheap), ("labels_nano54", labels)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    report = e2e.compute(tmp_path)
    fixed = report["strategies"]["fixed_strong(mini54)"]
    assert (fixed["correct"], fixed["wrong"], fixed["provider_error"], fixed["not_run"]) == (1, 1, 1, 61)
    assert fixed["scored_cases"] == 2 and fixed["generator_cost_cases"] == 2 and fixed["latency_cases"] == 2
    routed = report["strategies"]["classifier_nano54"]
    assert (routed["correct"], routed["wrong"], routed["provider_error"], routed["not_run"]) == (1, 1, 1, 61)
    assert routed["classifier_fallback_cases"] == 1 and routed["classifier_cost_cases"] == 2
    assert report["strategies"]["fixed_cheap(oss20)"]["not_run"] == 64
    pair = report["paired"]["classifier_nano54 vs fixed_strong(mini54)"]
    assert pair["scored_pairs"] == 2 and pair["completed_pairs"] == 3
    assert report["strong_only"]["determinable_cases"] == 2
    assert report["labels"]["nano54"]["not_run"] == 61


def test_torn_result_line_counts_as_not_run_and_does_not_corrupt_the_next_one(tmp_path):
    first, second = [case["case_id"] for case in e2e.heldout_cases()][:2]
    path = tmp_path / "answers_mini54.jsonl"
    good = {"case_id": first, "outcome": "success", "answer_pass": True, "latency_ms": 1,
            "prompt_tokens": 1, "completion_tokens": 1}
    path.write_text(json.dumps(good) + "\n" + '{"case_id": "' + second + '", "outco', encoding="utf-8")
    fixed = e2e.compute(tmp_path)["strategies"]["fixed_strong(mini54)"]
    assert (fixed["correct"], fixed["not_run"]) == (1, 63)
    append_row(path, good | {"case_id": second})
    assert set(read_rows(path)) == {first, second}


def test_cohort_report_does_not_route_unrun_labels_to_the_strong_model(tmp_path):
    first = quality.load_cases()[0]["case_id"]
    row = {"case_id": first, "status": "success", "difficulty": "easy", "task": "x", "cost_usd": "0.1", "latency_ms": 5}
    (tmp_path / "labels_qwen.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
    report = quality.compute(tmp_path)
    routed = report["strategies"]["classifier_qwen"]
    assert routed["not_run"] == 47 and sum(routed["to_model"].values()) == 1
    # Baseline thiếu cả file vẫn có mặt, toàn bộ là chưa chạy và không có cặp nào để so.
    assert report["strategies"]["classifier_nano54"]["not_run"] == 48
    assert report["paired"]["classifier_qwen vs classifier_nano54"]["scored_pairs"] == 0


# ── draft medium -> model mạnh ──


def test_drafts_prioritise_the_strong_model_for_medium_and_stay_inactive():
    described = medium.describe_drafts()
    assert described["activated"] is False
    old = described["policies"]["old_policy"]["rules"]
    new = described["policies"]["draft_medium_strong"]["rules"]
    assert old["medium"][0] == medium.CHEAP_MODEL and new["medium"][0] == medium.STRONG_MODEL
    assert old["easy"] == new["easy"] and old["hard"] == new["hard"]


def test_offline_recompute_reproduces_the_old_policy_from_stored_rows(tmp_path):
    report = medium.offline(tmp_path)
    for dataset, cases, correct in (("heldout64", 64, 42), ("confirm48", 48, 41)):
        old = report[dataset]["strategies"]["old_policy"]
        assert (old["cases"], old["correct"], old["not_run"]) == (cases, correct, 0)  # số của báo cáo 25/11
        medium_group = report[dataset]["groups"]["classifier_medium"]
        assert medium_group["draft_medium_strong"]["to_model"] in ({}, {medium.STRONG_MODEL: medium_group["old_policy"]["cases"]})


def live_run(tmp_path, monkeypatch, *, ledger_limit="1", timeout_models=(), database_url=None,
             classifier_statuses=None):
    sent, classifier_requests = [], []

    async def complete(**options):
        sent.append(options)
        if options["model"] in timeout_models:
            raise httpx.ReadTimeout("synthetic timeout")
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=30, completion_tokens=3))

    monkeypatch.setattr("litellm.acompletion", complete)
    settings = Settings(openai_api_key="synthetic-openai", groq_api_key="synthetic-groq", _env_file=None)
    ledger = open_ledger(tmp_path, Decimal(ledger_limit))
    status = asyncio.run(medium.run_live(
        [make_case("case-medium")], tmp_path, ledger, settings,
        classifier_client(classifier_requests, statuses=classifier_statuses), pause=0,
        database_url=database_url))
    return status, sent, classifier_requests


def test_draft_runs_through_gateway_and_litellm_with_masking_and_trace(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    status, sent, classifier_requests = live_run(tmp_path, monkeypatch)
    assert status == "completed" and len(sent) == 3 and len(classifier_requests) == 2  # fixed không gọi classifier
    for call in sent:
        assert EMAIL not in call["messages"][0]["content"] and SECRET not in call["messages"][0]["content"]
    rows = {s: read_rows(tmp_path / f"gateway_{s}.jsonl")["case-medium"] for s in medium.STRATEGIES}
    assert rows["old_policy"]["actual_model"] == medium.CHEAP_MODEL
    assert rows["draft_medium_strong"]["actual_model"] == medium.STRONG_MODEL
    draft = rows["draft_medium_strong"]
    assert draft["difficulty"] == "medium" and draft["request_id"].startswith("req_") and draft["policy_version"]
    strong_call = next(c for c in sent if c["model"] == f"openai/{medium.STRONG_MODEL}")
    assert strong_call["reasoning_effort"] == "low"
    traces = (tmp_path / "traces.jsonl").read_text(encoding="utf-8")
    assert draft["request_id"] in traces and EMAIL not in traces and SECRET not in traces


def test_gateway_fallback_is_masked_and_reserved_separately(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    strong = f"openai/{medium.STRONG_MODEL}"
    status, sent, _ = live_run(tmp_path, monkeypatch, timeout_models=(strong,))
    assert status == "completed"
    draft = read_rows(tmp_path / "gateway_draft_medium_strong.jsonl")["case-medium"]
    assert [a["status"] for a in draft["attempts"]] == ["timeout", "success"]
    assert draft["actual_model"] == medium.CHEAP_MODEL
    assert all(EMAIL not in c["messages"][0]["content"] and SECRET not in c["messages"][0]["content"] for c in sent)
    # Lượt timeout không có usage nên khoản dự phòng còn chờ đối soát; chi phí request chưa đầy đủ.
    assert open_ledger(tmp_path, Decimal(1)).totals()["pending_calls"] == 2  # draft và fixed-strong đều timeout
    assert draft["generator_cost_usd"] is None


def test_draft_gateway_denies_app_outside_egress_scope(tmp_path, monkeypatch):
    status, sent, classifier_requests = live_run(tmp_path, monkeypatch)
    assert status == "completed" and sent == [] and classifier_requests == []
    assert read_rows(tmp_path / "gateway_old_policy.jsonl")["case-medium"]["outcome"] == "egress_denied"


def test_draft_gateway_stops_at_the_ceiling_and_still_reports(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    status, sent, classifier_requests = live_run(tmp_path, monkeypatch, ledger_limit="0.0000001")
    assert status == "budget_stopped" and sent == [] and classifier_requests == []
    report = medium.live_report(tmp_path, [make_case("case-medium")], heldout_dir=tmp_path)
    assert report["strategies"]["draft_medium_strong"]["not_run"] == 1


def test_worst_case_plan_bounds_a_run_where_every_attempt_falls_back(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    plan = medium.worst_case_cost([make_case("case-medium")])
    both = tuple(f"{vendor}/{name}" for name, (vendor, _, _) in medium.MODEL_TERMS.items())
    live_run(tmp_path, monkeypatch, timeout_models=both)
    committed = open_ledger(tmp_path, Decimal(1)).totals()["committed_usd"]
    assert Decimal(0) < committed <= Decimal(plan["max_cost_usd"])
    assert len(plan["calls"]) == 3 and Decimal(plan["max_cost_usd"]) < Decimal("0.10")


def test_live_refuses_to_start_when_the_worst_case_exceeds_the_ceiling(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    monkeypatch.setattr(medium, "get_settings",
                        lambda: Settings(openai_api_key="k", groq_api_key="k", _env_file=None))
    monkeypatch.setattr(medium, "run_live", lambda *a, **k: pytest.fail("no provider call is allowed"))
    case_id = medium.live_cases(1)[0]["case_id"]
    args = ["live", "--output-dir", str(tmp_path), "--case-id", case_id, "--budget-usd", "0.001"]
    assert medium.main(args) == 2
    status = json.loads((tmp_path / "live_status.json").read_text(encoding="utf-8"))
    assert status["provider_calls"] == 0 and "vượt phần trần" in status["missing"][0]
    assert json.loads((tmp_path / "preflight.json").read_text(encoding="utf-8"))["within_budget"] is False
    assert not (tmp_path / "budget_ledger.jsonl").exists()


def test_budget_stop_inside_a_live_case_is_reported_as_not_run(tmp_path, monkeypatch):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", medium.APP_ID)
    classifier_only = medium.worst_case_cost([make_case("case-medium")])["calls"][0]["classifier_usd"]
    # HTTP 500 thiếu usage giữ khoản dự phòng, nên không còn chỗ cho lượt sinh.
    status, sent, classifier_requests = live_run(
        tmp_path, monkeypatch, ledger_limit=classifier_only, classifier_statuses=[500])
    assert status == "budget_stopped" and sent == [] and len(classifier_requests) == 1
    assert read_rows(tmp_path / "gateway_old_policy.jsonl")["case-medium"]["outcome"] == "budget_stopped"
    report = medium.live_report(tmp_path, [make_case("case-medium")], heldout_dir=tmp_path)
    assert report["strategies"]["old_policy"]["not_run"] == 1
    assert report["strategies"]["old_policy"]["provider_error"] == 0


def test_postgres_draft_database_must_be_a_test_database():
    with pytest.raises(SystemExit, match="database test"):
        medium.require_test_database("postgresql://user@127.0.0.1:5432/p135")


def test_live_preflight_records_missing_conditions_without_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(medium, "get_settings", lambda: Settings(openai_api_key="", groq_api_key="", _env_file=None))
    assert medium.main(["live", "--output-dir", str(tmp_path)]) == 2
    status = json.loads((tmp_path / "live_status.json").read_text(encoding="utf-8"))
    assert status["status"] == "pending_live_acceptance" and status["provider_calls"] == 0
    assert len(status["missing"]) == 4
