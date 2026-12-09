import json

import httpx
import pytest

from eval.run_jev_three_tier import JevClassifier, SmokeCase, route_case
from src.models.routing import ProviderCompletion


class RecordingProvider:
    def __init__(self):
        self.calls = []

    async def invoke(self, model_id, payload):
        self.calls.append((model_id, json.loads(payload)))
        return ProviderCompletion('{"result": "OK"}')


@pytest.mark.asyncio
@pytest.mark.parametrize(("label", "confidence", "tier", "classifier_status"), [
    ("easy", 0.90, "cheap", "success"),
    ("medium", 0.90, "medium", "success"),
    ("hard", 0.90, "strong", "success"),
    ("medium", 0.59, "strong", "low_confidence"),
    ("unexpected", 1.00, "strong", "error"),
])
async def test_jev_label_drives_the_three_tier_policy(label, confidence, tier, classifier_status):
    email = "sample.fixture@example.com"
    classifier_requests = []

    def respond(request):
        classifier_requests.append(json.loads(request.content))
        return httpx.Response(200, json={
            "model": "jev-1.14.0",
            "answers": {
                "task_type": {"type": "choice", "choice": "question_answering"},
                "difficulty": {"type": "choice", "choice": label, "confidence": confidence},
            },
            "usage": {"input_tokens": 21, "output_tokens": 4},
        })

    provider = RecordingProvider()
    case = SmokeCase("example", f"Kiểm tra phiếu thử cho {email}.", {"result": "OK"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        result = await route_case(case, JevClassifier(client), provider, request_id="test-request")

    assert result["classifier_status"] == classifier_status
    assert result["selected_tier"] == result["actual_tier"] == tier
    assert result["answer_pass"] is True
    assert [model_id for model_id, _ in provider.calls] == [tier]
    assert len(classifier_requests) == 1
    assert set(classifier_requests[0]) == {"model", "state", "questions"}
    assert email not in classifier_requests[0]["state"]
    assert email not in provider.calls[0][1]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_fixed_comparison_dispatches_the_requested_tier_without_classifying():
    provider = RecordingProvider()

    async def unexpected_request(request):
        pytest.fail("Fixed-model runs must not call Jev")

    case = SmokeCase("example", "Chỉ trả kết quả mẫu.", {"result": "OK"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected_request)) as client:
        result = await route_case(
            case, JevClassifier(client), provider, request_id="fixed-request", fixed_tier="medium",
        )

    assert result["actual_tier"] == "medium"
    assert result["classifier_status"] == "skipped"
    assert len(provider.calls) == 1
