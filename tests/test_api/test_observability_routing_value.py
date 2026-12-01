"""Overview cho thấy routing đáng hay không: phí classifier, phân bố độ khó, so một model (mentor K17).

Số kỳ vọng tính tay từ tests/fixtures/f04_traces.json (USD trên 1 triệu token):
model_strong 7,5 vào / 12 ra; model_balanced 7/9,6 trước 09:00 và 8/12 từ 09:00.
"""

from decimal import Decimal

import pytest

from src.services.observability import VersionedPricing, ingest_trace, metrics_summary
from src.services.observability_access import CallerContext

SUMMARY = "/api/v1/metrics/summary"
ENGINEER_A = {"Authorization": "Bearer engineer_a"}
ADMIN = {"Authorization": "Bearer admin"}


async def read(client, headers=ENGINEER_A, **params):
    response = await client.get(SUMMARY, params=params, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


def usd(value):
    return None if value is None else Decimal(value)


async def test_default_comparison_uses_most_expensive_model_and_matches_hand_calculation(f04_http_client):
    comparison = (await read(f04_http_client))["cost_comparison"]
    # req_001: 120×7,5 + 350×12 = 5100 → 0,0051. req_002: 100×7,5 + 50×12 = 1350 → 0,00135.
    assert comparison["model_id"] == "model_strong" and comparison["is_default"] is True
    assert usd(comparison["estimated_cost_usd"]) == Decimal("0.00645")
    # Chi phí thật cùng hai request, gồm cả lượt timeout và lượt lỗi: 0,0051 + 0,00258.
    assert usd(comparison["actual_cost_usd"]) == Decimal("0.00768")
    # req_003 bị hủy, không có câu trả lời nên không so được.
    assert comparison["coverage"] == {"available": 2, "total": 3}
    assert comparison["candidate_model_ids"] == ["model_balanced", "model_strong"]
    assert comparison["estimated"] is True and comparison["ignores_output_token_difference"] is True


async def test_chosen_model_is_priced_at_each_answer_dispatch_time(f04_http_client):
    comparison = (await read(f04_http_client, compare_model_id="model_balanced"))["cost_comparison"]
    # req_001 lúc 08:00:10: 120×7 + 350×9,6 = 4200. req_002 lúc 09:00: 100×8 + 50×12 = 1400.
    assert comparison["model_id"] == "model_balanced" and comparison["is_default"] is False
    assert usd(comparison["estimated_cost_usd"]) == Decimal("0.0056")
    assert usd(comparison["actual_cost_usd"]) == Decimal("0.00768")


async def test_missing_price_is_not_available_instead_of_zero(f04_http_client):
    comparison = (await read(f04_http_client, compare_model_id="model_unpriced"))["cost_comparison"]
    assert comparison["model_id"] == "model_unpriced"
    assert comparison["estimated_cost_usd"] is None and comparison["actual_cost_usd"] is None
    assert comparison["coverage"] == {"available": 0, "total": 3}
    # Trước 08:00 chưa có giá nào: cả mặc định cũng không bịa ra 0.
    early = await read(f04_http_client, ADMIN, to="2026-11-16T08:00:00Z")
    assert early["total_requests"] == 1
    assert early["cost_comparison"]["model_id"] is None
    assert early["cost_comparison"]["estimated_cost_usd"] is None


@pytest.mark.parametrize(("caller", "total", "estimate", "distribution"), [
    ("engineer_a", 3, "0.00645", [("hard", "model_balanced", 1), (None, "model_balanced", 1), (None, None, 1)]),
    # app_002: chỉ req_005 có câu trả lời, với 0 token đo được; req_004 lỗi.
    ("engineer_b", 2, None, [(None, "model_balanced", 1), (None, None, 1)]),
    ("admin", 5, "0.00645", [("hard", "model_balanced", 1), (None, "model_balanced", 2), (None, None, 2)]),
])
async def test_comparison_and_distribution_stay_in_app_scope(f04_http_client, caller, total, estimate, distribution):
    body = await read(f04_http_client, {"Authorization": f"Bearer {caller}"}, compare_model_id="model_strong")
    assert body["total_requests"] == total
    expected = Decimal(estimate) if estimate else Decimal(0)
    assert usd(body["cost_comparison"]["estimated_cost_usd"]) == expected
    assert [(r["difficulty"], r["model_id"], r["request_count"]) for r in body["routing_distribution"]] == distribution
    outside = await f04_http_client.get(
        SUMMARY, params={"application_id": "app_002", "compare_model_id": "model_strong"}, headers=ENGINEER_A,
    )
    assert outside.status_code == 404


async def test_empty_window_has_no_measurements(f04_http_client):
    body = await read(f04_http_client, **{"from": "2026-11-17", "to": "2026-11-18"})
    assert body["classifier_cost_usd"] is None and body["routing_distribution"] == []
    assert body["cost_comparison"] | {} == {
        "model_id": None, "is_default": True, "candidate_model_ids": [], "estimated_cost_usd": None,
        "actual_cost_usd": None, "coverage": {"available": 0, "total": 0}, "estimated": True,
        "ignores_output_token_difference": True,
    }


async def test_compare_model_id_is_validated_and_requires_auth(f04_http_client):
    invalid = await f04_http_client.get(SUMMARY, params={"compare_model_id": "../private"}, headers=ENGINEER_A)
    assert invalid.status_code == 422 and "private" not in invalid.text
    assert (await f04_http_client.get(SUMMARY, params={"compare_model_id": "model_strong"})).status_code == 401


def classified(request_id, app_id, *, classifier_model, cache=None):
    """Request easy có một lượt classifier 1000 token vào."""
    at = "2026-11-16T09:30:00Z"
    return {
        "id": request_id, "application_id": app_id, "created_at": at, "status": "success",
        "classification": {"task_type": "support", "difficulty": "easy", "confidence": 0.9},
        "routing": {"selected_model": "model_balanced", "actual_model": "model_balanced", "policy_version": "policy_v1"},
        "attempts": [{
            "model_id": "model_balanced", "attempt_number": 1, "status": "success", "dispatched_at": at,
            "usage": {"prompt_tokens": 1000, "completion_tokens": 500, "total_tokens": 1500},
        }],
        "auxiliary_calls": [{
            "model_id": classifier_model, "attempt_number": 1, "status": "success", "dispatched_at": at,
            "usage": {"prompt_tokens": 1000, "completion_tokens": 0, "total_tokens": 1000},
        }],
    }


@pytest.fixture
def classifier_pricing(f04_samples):
    from src.models.observability import ModelPrice

    prices = [*f04_samples["prices"], {
        "model_id": "classifier-small", "effective_from": "2026-11-16T08:00:00Z",
        "input_usd_per_million": "2", "output_usd_per_million": "2",
    }]
    return VersionedPricing(tuple(ModelPrice.model_validate(price) for price in prices))


def summary(store, pricing, **filters):
    return metrics_summary(store, CallerContext(role="platform_admin"), pricing, **filters)


def test_classifier_cost_is_part_of_total_and_of_routing_cost(f04_store, classifier_pricing):
    assert summary(f04_store, classifier_pricing).classifier_cost_usd == 0  # fixture gốc không gọi classifier
    ingest_trace(f04_store, classified("req_cls", "app_001", classifier_model="classifier-small"))
    result = summary(f04_store, classifier_pricing)
    assert result.classifier_cost_usd == Decimal("0.002")
    assert result.classifier_cost_coverage.model_dump() == {"available": 1, "total": 1}
    # Sinh: 1000×8 + 500×12 = 0,014; classifier 0,002.
    assert result.total_cost_usd == Decimal("0.00768") + Decimal("0.016")
    comparison = summary(f04_store, classifier_pricing, compare_model_id="model_strong").cost_comparison
    # Mốc so sánh không tốn classifier: 1000×7,5 + 500×12 = 0,0135.
    assert comparison.actual_cost_usd == Decimal("0.00768") + Decimal("0.016")
    assert comparison.estimated_cost_usd == Decimal("0.00645") + Decimal("0.0135")
    assert "classifier-small" not in comparison.candidate_model_ids
    assert summary(f04_store, classifier_pricing, model_id="model_strong").classifier_cost_usd == 0


def test_unpriced_classifier_call_is_not_zero_and_partial_cost_shows_coverage(f04_store, classifier_pricing):
    ingest_trace(f04_store, classified("req_unpriced", "app_001", classifier_model="classifier-unknown"))
    result = summary(f04_store, classifier_pricing)
    assert result.classifier_cost_usd is None
    assert result.classifier_cost_coverage.model_dump() == {"available": 0, "total": 1}
    # Request thiếu một phần chi phí không vào phép so sánh.
    assert result.cost_comparison.coverage.model_dump() == {"available": 3, "total": 6}
    ingest_trace(f04_store, classified("req_priced", "app_001", classifier_model="classifier-small"))
    partial = summary(f04_store, classifier_pricing)
    assert partial.classifier_cost_usd == Decimal("0.002")
    assert partial.classifier_cost_coverage.model_dump() == {"available": 1, "total": 2}


def test_cache_hits_are_left_out_of_the_comparison(f04_store, f04_pricing):
    before = summary(f04_store, f04_pricing, compare_model_id="model_strong").cost_comparison
    ingest_trace(f04_store, {
        "id": "req_hit", "application_id": "app_001", "created_at": "2026-11-16T09:30:00Z", "status": "success",
        "routing": {"selected_model": "model_balanced", "actual_model": "model_balanced", "policy_version": "policy_v1"},
        "estimated_cost_usd": "0", "cache": "hit", "cache_source_request_id": "req_001",
    })
    after = summary(f04_store, f04_pricing, compare_model_id="model_strong")
    assert after.cost_comparison == before
    assert after.total_requests == 6
