"""F04 API: lượt gọi classifier hiện trong trace, cộng vào chi phí và có dòng riêng theo model."""

import copy
from decimal import Decimal

import pytest

CLASSIFIER_ID = "classifier-gpt-5-4-nano"
ENGINEER_B = {"Authorization": "Bearer engineer_b"}
# model_strong: 100 + 100 token ở 7,5/12 USD mỗi 1M token.
ANSWER_COST = Decimal("0.00195")
# classifier: 1000 + 50 token ở 0,05/0,40 USD mỗi 1M token.
CLASSIFIER_COST = Decimal("0.00007")


@pytest.fixture
def f04_samples(f04_samples):
    samples = copy.deepcopy(f04_samples)
    samples["prices"].append({
        "model_id": CLASSIFIER_ID, "effective_from": "2026-11-16T00:00:00Z", "effective_to": None,
        "input_usd_per_million": "0.05", "output_usd_per_million": "0.40",
    })
    samples["traces"].append({
        "id": "req_006", "application_id": "app_002", "created_at": "2026-11-16T10:00:00Z", "status": "success",
        "classification": {"task_type": "general", "difficulty": "hard", "confidence": 0.9},
        "routing": {"selected_model": "model_strong", "actual_model": "model_strong", "policy_version": "policy_v1",
                    "reason": "Small LLM classification", "fallback_models": []},
        "attempts": [{
            "model_id": "model_strong", "attempt_number": 1, "status": "success",
            "dispatched_at": "2026-11-16T10:00:00.8Z", "latency_ms": 900,
            "usage": {"prompt_tokens": 100, "completion_tokens": 100, "total_tokens": 200},
        }],
        "auxiliary_calls": [{
            "model_id": CLASSIFIER_ID, "attempt_number": 1, "status": "success",
            "dispatched_at": "2026-11-16T10:00:00.1Z", "latency_ms": 650,
            "usage": {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050},
        }],
        "latency_ms": 1700, "fallback_used": False,
    })
    return samples


async def test_trace_detail_lists_classifier_call_and_full_request_cost(f04_http_client):
    response = await f04_http_client.get("/api/v1/requests/req_006", headers=ENGINEER_B)
    assert response.status_code == 200, response.text
    trace = response.json()
    (call,) = trace["auxiliary_calls"]
    assert call["model_id"] == CLASSIFIER_ID and Decimal(call["estimated_cost_usd"]) == CLASSIFIER_COST
    assert [attempt["model_id"] for attempt in trace["attempts"]] == ["model_strong"]
    assert trace["routing"]["fallback_models"] == [] and trace["fallback_used"] is False
    assert Decimal(trace["estimated_cost_usd"]) == ANSWER_COST + CLASSIFIER_COST

    history = await f04_http_client.get("/api/v1/requests", params={"model_id": CLASSIFIER_ID}, headers=ENGINEER_B)
    assert [row["id"] for row in history.json()["items"]] == ["req_006"]
    assert Decimal(history.json()["items"][0]["estimated_cost_usd"]) == ANSWER_COST + CLASSIFIER_COST


async def test_metrics_count_classifier_cost_once_per_request(f04_http_client):
    before = await f04_http_client.get(
        "/api/v1/metrics/summary", params={"to": "2026-11-16T10:00:00Z"}, headers=ENGINEER_B,
    )
    after = await f04_http_client.get("/api/v1/metrics/summary", headers=ENGINEER_B)
    assert after.status_code == 200, after.text
    body = after.json()
    assert body["total_requests"] == before.json()["total_requests"] + 1
    added = Decimal(body["total_cost_usd"]) - Decimal(before.json()["total_cost_usd"] or 0)
    assert added == ANSWER_COST + CLASSIFIER_COST
    assert body["fallback_count"] == before.json()["fallback_count"]

    by_model = await f04_http_client.get("/api/v1/metrics/by-model", headers=ENGINEER_B)
    rows = {row["model_id"]: row for row in by_model.json()}
    assert rows[CLASSIFIER_ID]["total_attempts"] == 1
    assert rows[CLASSIFIER_ID]["total_tokens"] == 1050
    assert Decimal(rows[CLASSIFIER_ID]["total_cost_usd"]) == CLASSIFIER_COST


async def test_classifier_call_stays_inside_app_scope(f04_http_client):
    engineer_a = {"Authorization": "Bearer engineer_a"}
    assert (await f04_http_client.get("/api/v1/requests/req_006", headers=engineer_a)).status_code == 404
    history = await f04_http_client.get("/api/v1/requests", params={"model_id": CLASSIFIER_ID}, headers=engineer_a)
    assert history.status_code == 200 and history.json()["items"] == []
    by_model = await f04_http_client.get("/api/v1/metrics/by-model", headers=engineer_a)
    assert CLASSIFIER_ID not in {row["model_id"] for row in by_model.json()}
