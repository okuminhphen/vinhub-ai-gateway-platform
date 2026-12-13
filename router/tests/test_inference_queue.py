import asyncio
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from irt_router.service.inference_queue import InferenceQueue, InferenceUnavailable


def test_capacity_rejects_extra_work_and_recovers():
    async def scenario():
        release = threading.Event()

        def predict(request):
            assert release.wait(2)
            return request

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(worker, capacity=2, timeout_ms=1000)
            active = asyncio.create_task(queue.predict(predict, {"id": 1}))
            queued = asyncio.create_task(queue.predict(predict, {"id": 2}))
            await asyncio.sleep(0)
            try:
                with pytest.raises(InferenceUnavailable, match="IRT_OVERLOADED"):
                    await queue.predict(predict, {"id": 3})
            finally:
                release.set()
            assert await asyncio.gather(active, queued) == [{"id": 1}, {"id": 2}]
            assert await queue.predict(predict, {"id": 4}) == {"id": 4}

    asyncio.run(scenario())


def test_expired_waiter_never_calls_predictor():
    async def scenario():
        release = threading.Event()
        calls = []

        def predict(request):
            calls.append(request["id"])
            assert release.wait(2)
            return request

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(worker, capacity=2, timeout_ms=200)
            active = asyncio.create_task(queue.predict(predict, {"id": 1}))
            queued = asyncio.create_task(queue.predict(predict, {"id": 2}))
            try:
                for task in (active, queued):
                    with pytest.raises(InferenceUnavailable, match="IRT_DEADLINE_EXCEEDED"):
                        await task
                assert calls == [1]
                assert queue.pending == 1
            finally:
                release.set()
            assert await queue.predict(predict, {"id": 3}) == {"id": 3}
            assert calls == [1, 3]

    asyncio.run(scenario())


def test_cancelled_waiter_releases_capacity():
    async def scenario():
        release = threading.Event()

        def predict(request):
            assert release.wait(2)
            return request

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(worker, capacity=2, timeout_ms=1000)
            active = asyncio.create_task(queue.predict(predict, {}))
            queued = asyncio.create_task(queue.predict(predict, {}))
            await asyncio.sleep(0)
            queued.cancel()
            try:
                with pytest.raises(asyncio.CancelledError):
                    await queued
                assert queue.pending == 1
            finally:
                release.set()
            assert await active == {}
            assert queue.pending == 0

    asyncio.run(scenario())


def test_shared_deadline_removes_waiter_before_irt_local_timeout():
    async def scenario():
        release = threading.Event()
        calls = []

        def predict(body):
            calls.append(body["id"])
            assert release.wait(2)
            return body

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(worker, capacity=2, timeout_ms=1000)
            first = asyncio.create_task(queue.predict(predict, {"id": 1}))
            await asyncio.sleep(0)
            try:
                deadline = asyncio.get_running_loop().time() + 0.04
                with pytest.raises(InferenceUnavailable, match="IRT_DEADLINE_EXCEEDED"):
                    await queue.predict(predict, {"id": 2}, deadline=deadline)
                assert queue.pending == 1
                assert calls == [1]
            finally:
                release.set()
            assert await first == {"id": 1}

    asyncio.run(scenario())


def test_microbatch_dispatches_together_and_keeps_result_order():
    async def scenario():
        batches = []

        def predict(request):
            return {"id": request["id"], "score": request["id"] * 10}

        def predict_batch(requests):
            batches.append([request["id"] for request in requests])
            return [predict(request) for request in requests]

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(
                worker, capacity=8, timeout_ms=1000, predict_batch=predict_batch,
                batch_size=3, batch_wait_ms=10,
            )
            results = await asyncio.gather(*(queue.predict(predict, {"id": i}) for i in range(5)))
            assert results == [{"id": i, "score": i * 10} for i in range(5)]
            assert batches == [[0, 1, 2], [3, 4]]
            assert queue.batches_by_size == [0, 0, 1, 1]
            assert queue.pending == 0

    asyncio.run(scenario())


def test_microbatch_drops_expired_and_cancelled_items_before_native_execution():
    async def scenario():
        release = threading.Event()
        calls = []

        def predict(request):
            calls.append(request["id"])
            return request

        def predict_batch(requests):
            return [predict(request) for request in requests]

        with ThreadPoolExecutor(max_workers=1) as worker:
            worker.submit(release.wait, 3)
            queue = InferenceQueue(
                worker, capacity=4, timeout_ms=1000, predict_batch=predict_batch, batch_size=3,
            )
            deadline = asyncio.get_running_loop().time() + 0.05
            expired = asyncio.create_task(queue.predict(predict, {"id": 1}, deadline=deadline))
            cancelled = asyncio.create_task(queue.predict(predict, {"id": 2}))
            live = asyncio.create_task(queue.predict(predict, {"id": 3}))
            try:
                await asyncio.sleep(0)
                cancelled.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await cancelled
                with pytest.raises(InferenceUnavailable, match="IRT_DEADLINE_EXCEEDED"):
                    await expired
                assert calls == []
            finally:
                release.set()
            assert await live == {"id": 3}
            assert calls == [3]

    asyncio.run(scenario())


def test_microbatch_error_isolated_to_the_bad_request():
    async def scenario():
        def predict(request):
            if request["bad"]:
                raise ValueError("malformed tools")
            return request

        def predict_batch(requests):
            return [predict(request) for request in requests]

        with ThreadPoolExecutor(max_workers=1) as worker:
            queue = InferenceQueue(
                worker, capacity=2, timeout_ms=1000, predict_batch=predict_batch, batch_size=2,
            )
            results = await asyncio.gather(
                queue.predict(predict, {"bad": True}), queue.predict(predict, {"bad": False}), return_exceptions=True,
            )
            assert isinstance(results[0], ValueError)
            assert results[1] == {"bad": False}
            assert queue.pending == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("code", ["IRT_OVERLOADED", "IRT_DEADLINE_EXCEEDED"])
def test_route_reports_typed_inference_failure(monkeypatch, code):
    from fastapi.testclient import TestClient

    from irt_router.service import app

    class UnavailableService:
        def __init__(self, cfg):
            pass

        async def route(self, body, headers, *, deadline=None):
            raise InferenceUnavailable(code)

    monkeypatch.setattr(app, "RouterService", UnavailableService)
    with TestClient(app.create_app({"inference_capacity": 1})) as client:
        response = client.post("/route", json={"model": "auto", "question": "Example"})
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": code}}


def test_route_rejects_expired_gateway_deadline_before_dispatch(monkeypatch):
    from fastapi.testclient import TestClient

    from irt_router.service import app

    class RouterSpy:
        def __init__(self, cfg):
            pass

        async def route(self, body, headers, *, deadline=None):
            pytest.fail("The expired request reached inference")

    monkeypatch.setattr(app, "RouterService", RouterSpy)
    with TestClient(app.create_app({"inference_capacity": 1})) as client:
        response = client.post(
            "/route", json={"model": "auto", "question": "Example"},
            headers={"X-IRT-Deadline-Unix-Ms": str(time.time_ns() // 1_000_000 - 100)},
        )
    assert response.status_code == 503
    assert response.json() == {"detail": {"code": "IRT_DEADLINE_EXCEEDED"}}


def test_route_cancels_queued_work_when_gateway_disconnects(monkeypatch):
    from irt_router.service import app

    async def scenario():
        started = asyncio.Event()
        cancelled = asyncio.Event()
        incoming = asyncio.Queue()
        outgoing = []

        class RouterSpy:
            def __init__(self, cfg):
                pass

            async def route(self, body, headers, *, deadline=None):
                assert deadline > asyncio.get_running_loop().time()
                started.set()
                try:
                    await asyncio.Future()
                finally:
                    cancelled.set()

        async def send(message):
            outgoing.append(message)

        deadline_ms = str(time.time_ns() // 1_000_000 + 2000).encode()
        monkeypatch.setattr(app, "RouterService", RouterSpy)
        http_app = app.create_app({"inference_capacity": 1})
        scope = {
            "type": "http", "method": "POST", "path": "/route", "query_string": b"",
            "headers": [(b"content-type", b"application/json"), (b"x-irt-deadline-unix-ms", deadline_ms)],
        }
        await incoming.put({"type": "http.request", "body": b'{"model":"auto","question":"Example"}'})
        task = asyncio.create_task(http_app(scope, incoming.get, send))
        await asyncio.wait_for(started.wait(), timeout=1)
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(task, timeout=1)
        assert cancelled.is_set()
        assert outgoing[0]["status"] == 499

    asyncio.run(scenario())
