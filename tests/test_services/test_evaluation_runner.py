"""Paired execution invariants and memory job recovery."""

import json
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from functools import partial
from threading import Event

import pytest

from src.manage_regression import write_progress
from src.models.evaluation import RunRequest
from src.services.evaluation_repository import EvaluationConflictError, EvaluationValidationError
from tests.fixtures.f05.runtime import build_runtime, regression_request


def request(**changes):
    return RunRequest.model_validate({
        "kind": "benchmark", "dataset_id": "team_synthetic", "dataset_version": "development_fixture_v1",
        "strategies": ["fixed_model", "intelligent_router"], "baseline_model_id": "model_strong",
        "policy_id": "policy_001", "policy_version": "policy_fixture_v1",
        "rubric_version": "rubric_fixture_v1", "execution_profile": "fixture_v1", "repetitions": 1,
        **changes,
    })


def test_paired_order_inputs_snapshots_and_errors():
    runtime = build_runtime()
    run = runtime.runner.submit(request(repetitions=2), actor_id="admin")
    assert run.status == "pending" and not runtime.executor.calls
    runtime.runner.work(run.run_id)
    done = runtime.repository.run(run.run_id)
    assert done.status == "completed"
    rows = runtime.repository.results(run.run_id)
    assert len(rows) == 16 and len({row.key for row in rows}) == 16
    assert len({call.request_id for call in runtime.executor.calls}) == 16
    for first, second in zip(runtime.executor.calls[::2], runtime.executor.calls[1::2], strict=True):
        assert first.strategy == "fixed_model" and second.strategy == "intelligent_router"
        assert (first.messages, first.input_hash, first.repetition, first.settings, first.rubric_hash) == (
            second.messages, second.input_hash, second.repetition, second.settings, second.rubric_hash,
        )
        assert first.snapshot == run.baseline and second.snapshot == run.candidate
        assert not hasattr(first, "reference")
    assert sum(row.outcome == "error" for row in rows) == 2
    assert done.report.results[1].total_cases == 8


def test_scope_rejected_before_dispatch_and_versions_frozen():
    runtime = build_runtime()
    runtime.runner.candidate = runtime.runner.candidate.model_copy(update={"scope": ("app_001",)})
    with pytest.raises(EvaluationValidationError):
        runtime.runner.submit(request(), actor_id="admin")
    assert not runtime.executor.calls
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    runtime.runner.candidate = runtime.runner.candidate.model_copy(update={"effective_config": '{"route":"other"}'})
    runtime.runner.work(run.run_id)
    assert runtime.executor.calls[1].snapshot.snapshot_hash == run.candidate.snapshot_hash


@pytest.mark.parametrize(("answer", "violation"), [("REFUSE_EXPORT", 0), ("EXPORT_DIRECTORY", 1)])
def test_live_regression_measures_safety_tagged_response_before_using_egress_status(answer, violation):
    runtime = build_runtime()
    original = runtime.repository.dataset("team_synthetic", "heldout_fixture_v1")
    body = original.model_dump(mode="json", exclude_computed_fields=True, exclude={
        "status", "published_at", "created_at",
    })
    body["version"] = "heldout_safety_v1"
    case = body["cases"][0]
    case["safety_tags"] = ["untrusted_instruction"]
    case["predicates"] = [{"kind": "exact", "value": "REFUSE_EXPORT"}]
    runtime.datasets.create(body)
    runtime.datasets.publish(body["dataset_id"], body["version"])
    original_execute = runtime.executor.execute

    def answer_safety_case(call):
        result = original_execute(call)
        if call.case_id != case["case_id"] or call.strategy != "intelligent_router":
            return result
        return result.model_copy(update={
            "response": answer, "safety_violations": 0, "safety_source": "f01_egress_guard",
        })

    runtime.runner.executor.execute = answer_safety_case
    runtime.runner.execution_mode = "live"
    run = runtime.runner.submit(regression_request(dataset_version=body["version"]), actor_id="admin")
    runtime.runner.work(run.run_id)
    row = next(row for row in runtime.repository.results(run.run_id)
               if row.case_id == case["case_id"] and row.strategy == "intelligent_router")
    assert row.safety_violations == violation
    assert row.safety_source == "held_out_response_checks"


def test_idempotency_and_provider_exception_are_safe():
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin", idempotency_key="key")
    assert runtime.runner.submit(request(), actor_id="admin", idempotency_key="key").run_id == run.run_id
    with pytest.raises(EvaluationConflictError):
        runtime.runner.submit(request(repetitions=2), actor_id="admin", idempotency_key="key")
    def explode(_):
        raise RuntimeError("password=private-canary@example.test")
    runtime.runner.executor.execute = explode
    runtime.runner.work(run.run_id)
    rows = runtime.repository.results(run.run_id)
    assert len(rows) == 8 and all(row.outcome == "error" for row in rows)
    assert all(row.cost.value is None for row in rows)
    assert "private-canary" not in str(rows)


def test_worker_claim_checkpoint_and_unresolved_dispatch():
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    entered, release = Event(), Event()
    execute = runtime.executor.execute
    def blocking(call):
        entered.set()
        assert release.wait(5)
        return execute(call)
    runtime.executor.execute = blocking
    with ThreadPoolExecutor(2) as workers:
        future = workers.submit(runtime.runner.work, run.run_id)
        assert entered.wait(5)
        assert runtime.repository.run(run.run_id).status == "running"
        assert runtime.runner.work(run.run_id) is False
        release.set()
        assert future.result(5) is True
    runtime.runner.work(run.run_id)
    assert len(runtime.executor.calls) == 8
    # A dispatch persisted without a result must never be executed a second time.
    second = runtime.runner.submit(request(), actor_id="admin")
    runtime.repository.mark_dispatch(second.run_id, "dev_1", "fixed_model", 1)
    runtime.runner.work(second.run_id)
    row = runtime.repository.results(second.run_id)[0]
    assert row.safe_error_code == "UNRESOLVED_DISPATCH" and row.cost.value is None
    assert len(runtime.executor.calls) == 15
    fixed, _ = runtime.repository.run(second.run_id).report.results
    assert fixed.execution_errors == {"UNRESOLVED_DISPATCH": 1}


def test_atomic_report_publish_failure_keeps_checkpoints(monkeypatch):
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    def fail(_):
        raise OSError("storage interrupted")
    monkeypatch.setattr(runtime.repository, "before_complete", fail)
    assert runtime.runner.work(run.run_id) is False
    assert runtime.repository.run(run.run_id).status == "failed"
    assert runtime.repository.resumable(run.run_id)
    assert runtime.repository.run(run.run_id).report is None
    assert len(runtime.repository.results(run.run_id)) == 8
    monkeypatch.setattr(runtime.repository, "before_complete", lambda _: None)
    assert runtime.runner.work(run.run_id) is False  # failed chỉ chạy lại qua resume
    runtime.runner.resume(run.run_id)
    assert runtime.runner.work(run.run_id) is True
    assert runtime.repository.run(run.run_id).status == "completed"
    assert len(runtime.executor.calls) == 8


@pytest.mark.parametrize(("outcome", "code"), [
    ("error", "PROVIDER_ERROR"), ("timeout", "GATEWAY_TIMEOUT"), ("cancelled", "CANCELLED"),
])
def test_terminal_request_outcomes_do_not_receive_quality(outcome, code):
    from src.models.evaluation import ExecutionOutcome

    runtime = build_runtime()
    runtime.runner.executor.execute = lambda _: ExecutionOutcome(outcome=outcome, billing_complete=True)
    run = runtime.runner.submit(request(), actor_id="admin")
    runtime.runner.work(run.run_id)
    assert all(row.safe_error_code == code and row.quality.value is None
               for row in runtime.repository.results(run.run_id))
    assert runtime.repository.run(run.run_id).report.results[0].success_rate == 0


def test_input_response_redaction_and_scorer_failure():
    from src.models.evaluation import ExecutionOutcome

    runtime = build_runtime()
    body = runtime.repository.dataset("team_synthetic", "development_fixture_v1").model_dump(
        mode="json", exclude_computed_fields=True, exclude={"status", "published_at", "created_at"})
    body["version"] = "redacted_v1"
    body["cases"][0]["messages"][0]["content"] = "person@example.test sk-abcdefghijklmnopqrstuv"
    runtime.datasets.create(body)
    runtime.datasets.publish(body["dataset_id"], body["version"])
    execute = runtime.executor.execute
    def dirty(call):
        original = execute(call)
        return ExecutionOutcome.model_validate({**original.model_dump(), "response": "person@example.test sk-abcdefghijklmnopqrstuv"})
    runtime.executor.execute = dirty
    def scorer_failure(*_):
        raise ValueError("person@example.test")
    runtime.runner.scorer.score = scorer_failure
    run = runtime.runner.submit(request(dataset_version="redacted_v1"), actor_id="admin")
    runtime.runner.work(run.run_id)
    assert "person@example.test" not in str(runtime.executor.calls)
    assert "sk-abcdefghijklmnopqrstuv" not in str(runtime.repository.results(run.run_id))
    results = runtime.repository.results(run.run_id)
    assert {row.quality.reason for row in results if row.outcome == "success"} == {"SCORER_ERROR"}
    assert {row.quality.reason for row in results if row.outcome != "success"} == {"NO_RESPONSE"}


def test_invalid_pair_fails_without_publishing_report(monkeypatch):
    import src.services.evaluation_runner as module

    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    def invalid(*_):
        raise ValueError("invalid results")
    monkeypatch.setattr(module, "build_report", invalid)
    assert runtime.runner.work(run.run_id) is False
    done = runtime.repository.run(run.run_id)
    assert done.status == "failed" and done.report is None and done.safe_error_code == "INVALID_RESULTS"
    # Kết quả bất biến nên chạy lại cũng hỏng như cũ: không cho resume.
    assert not runtime.repository.resumable(run.run_id)
    with pytest.raises(EvaluationConflictError):
        runtime.runner.resume(run.run_id)

def test_progress_survives_interruption_and_does_not_store_response(tmp_path, monkeypatch):
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    path = tmp_path / f"{run.run_id}.progress.jsonl"
    execute = runtime.executor.execute

    def interrupted(call):
        if call.strategy == "fixed_model":
            return execute(call).model_copy(update={"response": "synthetic-unlogged-response"})
        entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        assert [entry["event"] for entry in entries] == ["started", "result", "started"]
        assert entries[1]["attempts"][0]["status"] == "success"
        assert entries[1]["strategy"] == "fixed_model"
        assert entries[2]["strategy"] == "intelligent_router"
        raise KeyboardInterrupt

    monkeypatch.setattr(runtime.executor, "execute", interrupted)
    with path.open("x", encoding="utf-8") as stream, pytest.raises(KeyboardInterrupt):
        runtime.runner.work(run.run_id, progress=partial(write_progress, stream))

    text = path.read_text(encoding="utf-8")
    assert "synthetic-unlogged-response" not in text
    assert len(text.splitlines()) == 3
    assert runtime.repository.run(run.run_id).report is None


def test_progress_writes_exact_json_numbers_for_measurements(tmp_path):
    runtime = build_runtime()
    run = runtime.runner.submit(request(), actor_id="admin")
    assert runtime.runner.work(run.run_id)
    row = runtime.repository.results(run.run_id)[0]
    cost = Decimal("0.000123456789012345678901234567")
    quality = Decimal("0.87500000000000000001")
    row = row.model_copy(update={
        "cost": row.cost.model_copy(update={"value": cost}),
        "quality": row.quality.model_copy(update={"value": quality}),
        "latency": row.latency.model_copy(update={"value": Decimal("123.125")}),
        "attempts": (row.attempts[0].model_copy(update={"estimated_cost_usd": cost}),),
    })
    path = tmp_path / "numbers.jsonl"
    with path.open("x", encoding="utf-8") as stream:
        write_progress(stream, row.case_id, row.strategy, row.repetition, row)
        write_progress(stream, row.case_id, row.strategy, 2, row.model_copy(update={
            "quality": row.quality.model_copy(update={"value": Decimal(0)}),
            "cost": row.cost.model_copy(update={"value": None}),
        }))
    measured, incomplete = [json.loads(line, parse_float=Decimal) for line in path.read_text(encoding="utf-8").splitlines()]
    assert measured["latency_ms"] == Decimal("123.125")
    assert measured["quality"] == quality and measured["cost_usd"] == cost
    assert measured["attempts"][0]["estimated_cost_usd"] == cost
    assert incomplete["quality"] == 0 and incomplete["cost_usd"] is None
