"""Heartbeat, nhận lại claim hết hạn và chạy tiếp run (mentor K7.1)."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from src.services.evaluation_repository import CLAIM_STALE_AFTER, EvaluationConflictError
from tests.fixtures.f05.runtime import benchmark_request, build_runtime

STALE_MS = int(CLAIM_STALE_AFTER.total_seconds() * 1000) + 1


def submitted():
    runtime = build_runtime()
    return runtime, runtime.runner.submit(benchmark_request(), actor_id="admin")


def die_after(runtime, run_id, saved: int):
    """Mô phỏng tiến trình bị kill sau ``saved`` kết quả: claim còn lại, không có lệnh dọn dẹp nào chạy."""
    owner = runtime.repository.claim(run_id)
    run = runtime.repository.run(run_id)
    keys = [(case, strategy) for case in run.dataset.cases for strategy in ("fixed_model", "intelligent_router")]
    for case, strategy in keys[:saved]:
        runtime.repository.save_result(runtime.runner._execute(run, case, strategy, 1))
        assert runtime.repository.heartbeat(run_id, owner)
    return owner, keys


def test_claim_is_reclaimed_only_after_two_minutes_without_heartbeat():
    runtime, run = submitted()
    first = runtime.repository.claim(run.run_id)
    runtime.clock.advance(STALE_MS - 1_000)
    assert runtime.repository.claim(run.run_id) is None
    assert not runtime.repository.resumable(run.run_id)
    runtime.clock.advance(1_000)
    assert runtime.repository.resumable(run.run_id)
    second = runtime.repository.claim(run.run_id)
    assert second and second != first
    # Worker cũ không gia hạn hay nhả được claim của worker mới.
    assert runtime.repository.heartbeat(run.run_id, first) is False
    runtime.repository.release(run.run_id, first)
    assert runtime.repository.heartbeat(run.run_id, second)


def test_heartbeat_extends_the_claim():
    runtime, run = submitted()
    owner = runtime.repository.claim(run.run_id)
    runtime.clock.advance(STALE_MS - 1_000)
    assert runtime.repository.heartbeat(run.run_id, owner)
    runtime.clock.advance(STALE_MS - 1_000)
    assert runtime.repository.claim(run.run_id) is None


def test_dead_worker_run_is_finished_without_repeating_saved_results():
    runtime, run = submitted()
    die_after(runtime, run.run_id, saved=3)
    saved = {row.key: row for row in runtime.repository.results(run.run_id)}
    assert runtime.runner.work(run.run_id) is False  # claim còn mới
    runtime.clock.advance(STALE_MS)
    runtime.runner.resume(run.run_id)
    assert runtime.runner.work(run.run_id) is True
    done = {row.key: row for row in runtime.repository.results(run.run_id)}
    assert len(runtime.executor.calls) == 8
    assert len({(call.case_id, call.strategy, call.repetition) for call in runtime.executor.calls}) == 8
    assert all(done[key] == row for key, row in saved.items())
    assert runtime.repository.run(run.run_id).status == "completed"


def test_dispatch_without_result_is_not_sent_again_after_reclaim():
    runtime, run = submitted()
    _, keys = die_after(runtime, run.run_id, saved=1)
    case, strategy = keys[1]
    assert runtime.repository.mark_dispatch(run.run_id, case.case_id, strategy, 1)
    runtime.clock.advance(STALE_MS)
    assert runtime.runner.work(run.run_id) is True
    assert len(runtime.executor.calls) == 7
    unresolved = [row for row in runtime.repository.results(run.run_id) if row.safe_error_code == "UNRESOLVED_DISPATCH"]
    assert [(row.case_id, row.strategy) for row in unresolved] == [(case.case_id, strategy)]


@pytest.mark.parametrize("target", ["results", "save_result", "mark_dispatch", "complete"])
def test_unexpected_error_fails_the_run_releases_the_claim_and_allows_resume(monkeypatch, caplog, target):
    runtime, run = submitted()
    original = getattr(runtime.repository, target)

    def broken(*_args, **_kwargs):
        raise RuntimeError("password=private-canary@example.test")

    monkeypatch.setattr(runtime.repository, target, broken)
    with caplog.at_level(logging.ERROR, logger="ai20k.evaluation"):
        assert runtime.runner.work(run.run_id) is False
    assert "RuntimeError" in caplog.text and "private-canary" not in caplog.text
    failed = runtime.repository.run(run.run_id)
    assert failed.status == "failed" and failed.report is None
    assert runtime.repository.resumable(run.run_id)

    monkeypatch.setattr(runtime.repository, target, original)
    assert runtime.runner.resume(run.run_id).status == "pending"
    assert runtime.repository.run(run.run_id).safe_error_code is None
    assert runtime.runner.work(run.run_id) is True  # claim cũ đã được nhả, không phải chờ hết hạn
    assert len({(call.case_id, call.strategy) for call in runtime.executor.calls}) == len(runtime.executor.calls)
    assert runtime.repository.run(run.run_id).status == "completed"


def test_executor_setup_error_outside_case_handling_fails_the_run(monkeypatch):
    runtime, run = submitted()

    class Resolver:
        def executor_for(self, _run):
            raise ConnectionError("database unavailable")

    monkeypatch.setattr(runtime.runner, "live_resolver", Resolver())
    assert runtime.runner.work(run.run_id) is False
    assert runtime.repository.run(run.run_id).status == "failed"
    assert not runtime.executor.calls


def test_error_after_completion_still_surfaces_and_keeps_the_report(monkeypatch):
    runtime, run = submitted()

    class Resolver:
        def executor_for(self, _run):
            return runtime.executor

        def on_completed(self, *_args):
            raise ConnectionError("regression record store unavailable")

    monkeypatch.setattr(runtime.runner, "live_resolver", Resolver())
    with pytest.raises(ConnectionError):
        runtime.runner.work(run.run_id)
    assert runtime.repository.run(run.run_id).status == "completed"


def test_slow_worker_that_lost_its_claim_stops_without_failing_the_run():
    runtime, run = submitted()
    entered, release = Event(), Event()
    execute = runtime.executor.execute
    first_call = []

    def slow_first_call(request):
        if not first_call:
            first_call.append(request)
            entered.set()
            assert release.wait(5)
        return execute(request)

    runtime.executor.execute = slow_first_call
    with ThreadPoolExecutor(1) as workers:
        slow = workers.submit(runtime.runner.work, run.run_id)
        assert entered.wait(5)
        runtime.clock.advance(STALE_MS)
        assert runtime.runner.work(run.run_id) is True  # worker mới nhận claim và hoàn tất
        release.set()
        assert slow.result(5) is False
    assert runtime.repository.run(run.run_id).status == "completed"
    rows = runtime.repository.results(run.run_id)
    assert len(rows) == 8
    assert [row.safe_error_code for row in rows].count("UNRESOLVED_DISPATCH") == 1


def test_live_run_is_not_resumed_under_a_different_runtime(monkeypatch):
    runtime = build_runtime(routing_fingerprint="a" * 64)
    run = runtime.runner.submit(benchmark_request(), actor_id="admin")

    class Resolver:
        routing_fingerprint = "b" * 64

        def executor_for(self, _run):
            raise AssertionError("Không được dựng executor khi runtime đã đổi")

    monkeypatch.setattr(runtime.runner, "live_resolver", Resolver())
    with pytest.raises(EvaluationConflictError):
        runtime.runner.resume(run.run_id)
    assert runtime.runner.work(run.run_id) is False
    assert not runtime.executor.calls


def test_completed_run_cannot_be_resumed():
    runtime, run = submitted()
    assert runtime.runner.work(run.run_id)
    assert not runtime.repository.resumable(run.run_id)
    with pytest.raises(EvaluationConflictError):
        runtime.runner.resume(run.run_id)
