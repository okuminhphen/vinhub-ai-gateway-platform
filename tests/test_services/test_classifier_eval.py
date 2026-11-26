"""F05 classifier diagnostics report the policy's fallback and guard live egress."""

import hashlib
import json
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from openai import AsyncOpenAI

from eval import run_classifier_eval as classifier_eval
from src.services.prompt_classifier import load_classifier_prompt


def test_difficulty_projection_counts_provider_error_and_low_confidence_as_strong():
    rows = [
        {"expected_difficulty": "hard", "difficulty": "easy", "classifier_status": "success"},
        {"expected_difficulty": "hard", "difficulty": "medium", "classifier_status": "low_confidence"},
        {"expected_difficulty": "medium", "difficulty": "easy", "classifier_status": "success"},
        {"expected_difficulty": "easy", "difficulty": None, "classifier_status": "error"},
        {"expected_difficulty": "easy", "difficulty": "hard", "classifier_status": "success"},
    ]
    assert classifier_eval.routing_counts(rows) == {
        "expected_hard": 2, "hard_to_cheap": 1, "nonhard_to_strong": 2,
        "strong": 3, "accepted_classifier_label": 3,
    }


async def test_live_classifier_suite_requires_explicit_fixture_egress(monkeypatch, tmp_path):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", "app_other")
    with pytest.raises(SystemExit, match="outside the process egress allowlist"):
        await classifier_eval.run("v2", None, tmp_path, budget_usd=Decimal(1))
    assert not list(tmp_path.iterdir())


async def test_experimental_classifier_records_prompt_and_only_sends_selected_cases(monkeypatch, tmp_path):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", classifier_eval.APP_ID)
    monkeypatch.setattr(classifier_eval, "get_settings", lambda: SimpleNamespace(groq_api_key="fixture-key"))
    corpus = [
        {"id": name, "task_type": "reasoning", "expected_difficulty": "hard", "prompt": name}
        for name in ("selected", "excluded")
    ]
    monkeypatch.setattr(classifier_eval, "RoutingSuite", lambda: SimpleNamespace(classifier=corpus))
    prompt = "Label the request."
    sent = []

    def respond(request):
        messages = json.loads(request.content)["messages"]
        sent.append(messages)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"task_type":"reasoning","difficulty":"hard","confidence":0.9}'}}],
        })

    monkeypatch.setattr(classifier_eval, "AsyncOpenAI", lambda **kwargs: AsyncOpenAI(
        **(kwargs | {"http_client": httpx.AsyncClient(transport=httpx.MockTransport(respond))}),
    ))
    assert await classifier_eval.run("v1", None, tmp_path, prompt_override=prompt,
                                     selected_case_ids=frozenset({"selected"}), min_interval_seconds=5.5,
                                     budget_usd=Decimal(1)) == 0
    assert sent == [[{"role": "system", "content": prompt}, {"role": "user", "content": "<prompt>\nselected\n</prompt>"}]]
    artifact, = tmp_path.glob("*/report.json")
    report = json.loads(artifact.read_text(encoding="utf-8"))
    assert (report["dataset_count"], report["evaluated"], report["prompt_version"]) == (2, 1, "experimental_override")
    assert report["system_prompt_sha256"] == hashlib.sha256(prompt.encode()).hexdigest()


@pytest.mark.parametrize(("model", "effort", "output_cap", "cost", "provider", "host"), [
    ("qwen/qwen3.8-27b", "none", 64, "0.00036", "groq", "api.groq.com"),
    ("openai/gpt-oss-20b", "low", 512, "0.00003", "groq", "api.groq.com"),
    ("gpt-5-nano-2025-08-07", "minimal", 256, "0.00003", "openai", "api.openai.com"),
])
async def test_classifier_suite_uses_selected_prompt_and_masks_fixture_input(
    monkeypatch, tmp_path, model, effort, output_cap, cost, provider, host,
):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", classifier_eval.APP_ID)
    monkeypatch.setattr(
        classifier_eval, "get_settings",
        lambda: SimpleNamespace(groq_api_key="synthetic-groq-key", openai_api_key="synthetic-openai-key"),
    )
    address = "router-fixture@example.test"
    corpus = [
        {"id": "example", "task_type": "reasoning", "expected_difficulty": "hard",
         "prompt": f"Compare plans and defend the choice. Contact {address}."},
        {"id": "second", "task_type": "reasoning", "expected_difficulty": "hard",
         "prompt": "Select a storage architecture and justify the trade-offs."},
    ]
    monkeypatch.setattr(classifier_eval, "RoutingSuite", lambda: SimpleNamespace(classifier=corpus))
    sent = []

    async def no_wait(_duration):
        pass

    monkeypatch.setattr(classifier_eval, "asyncio", SimpleNamespace(sleep=no_wait))

    def respond(request):
        assert request.url.host == host
        assert request.headers["Authorization"] == f"Bearer synthetic-{provider}-key"
        body = json.loads(request.content)
        assert body["messages"][0]["content"] == load_classifier_prompt("v2")
        assert (body["model"], body["reasoning_effort"], body["max_completion_tokens"]) == (model, effort, output_cap)
        assert address not in body["messages"][1]["content"]
        sent.append(body["messages"][1]["content"])
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"task_type":"reasoning","difficulty":"hard","confidence":0.9}'}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 25, "total_tokens": 125},
        })

    monkeypatch.setattr(classifier_eval, "AsyncOpenAI", lambda **kwargs: AsyncOpenAI(
        **(kwargs | {"http_client": httpx.AsyncClient(transport=httpx.MockTransport(respond))}),
    ))
    assert await classifier_eval.run("v2", None, tmp_path, model=model, budget_usd=Decimal(1)) == 0
    artifact, = tmp_path.glob("*/report.json")
    report = json.loads(artifact.read_text(encoding="utf-8"))
    assert report["prompt_version"] == "v2"
    assert report["model"] == model and report["provider"] == provider and report["estimated_list_price_usd"] == cost
    assert report["both_correct"] == 2 and report["routing"]["hard_to_cheap"] == 0
    case_file = artifact.with_name("cases.jsonl")
    recorded = case_file.read_text(encoding="utf-8").splitlines(keepends=True)
    assert all(address not in row for row in recorded)

    artifact.unlink()
    case_file.write_text(recorded[0], encoding="utf-8")
    with pytest.raises(SystemExit, match="different prompt"):
        await classifier_eval.run("v1", None, tmp_path, resume=artifact.parent, model=model, budget_usd=Decimal(1))
    assert await classifier_eval.run("v2", None, tmp_path, resume=artifact.parent, model=model,
                                     budget_usd=Decimal(1)) == 0
    assert len(sent) == 3 and sent[2] == sent[1]
    assert len(case_file.read_text(encoding="utf-8").splitlines()) == 2
    assert json.loads(artifact.read_text(encoding="utf-8"))["both_correct"] == 2


async def test_classifier_suite_stops_at_the_ceiling_and_resume_shares_it(monkeypatch, tmp_path):
    monkeypatch.setenv("F01_EXTERNAL_EGRESS_APP_IDS", classifier_eval.APP_ID)
    monkeypatch.setattr(classifier_eval, "get_settings", lambda: SimpleNamespace(groq_api_key="fixture-key"))
    corpus = [{"id": name, "task_type": "reasoning", "expected_difficulty": "hard", "prompt": name}
              for name in ("first", "second")]
    monkeypatch.setattr(classifier_eval, "RoutingSuite", lambda: SimpleNamespace(classifier=corpus))
    sent = []

    def respond(request):
        sent.append(request.content)
        return httpx.Response(429, json={"error": {"message": "synthetic"}})

    monkeypatch.setattr(classifier_eval, "AsyncOpenAI", lambda **kwargs: AsyncOpenAI(
        **(kwargs | {"http_client": httpx.AsyncClient(transport=httpx.MockTransport(respond))}),
    ))

    async def no_wait(_duration):
        pass

    monkeypatch.setattr(classifier_eval, "asyncio", SimpleNamespace(sleep=no_wait))
    probe = tmp_path / "probe"
    await classifier_eval.run("v1", None, probe, budget_usd=Decimal(1), selected_case_ids=frozenset({"first"}))
    ledger = [json.loads(line) for line in (probe / "budget_ledger.jsonl").read_text(encoding="utf-8").splitlines()]
    one_call, = [Decimal(event["amount"]) for event in ledger if event["event"] == "reserve"]
    ceiling = one_call * Decimal("1.5")  # đủ đúng một lượt: lượt 429 giữ nguyên khoản dự phòng
    sent.clear()
    tmp_path = tmp_path / "run"
    assert await classifier_eval.run("v1", None, tmp_path, budget_usd=ceiling) == 1
    assert len(sent) == 1
    report_path, = tmp_path.glob("*/report.json")
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["stopped_by_budget"] and report["evaluated"] == 1
    # Chạy lại lỗi tạm thời dùng chung sổ: không còn chỗ nên không gửi thêm lượt nào.
    assert await classifier_eval.run("v1", report_path.parent, tmp_path, budget_usd=ceiling) == 1
    assert len(sent) == 1
