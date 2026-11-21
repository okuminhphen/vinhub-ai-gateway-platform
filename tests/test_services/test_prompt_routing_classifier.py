"""Integration test F01 với Small LLM classifier: PromptRouter thật, classifier và provider giả lập.

Kiểm tra cách router dùng nhãn của classifier, ngưỡng tin cậy, phương án dự
phòng khi classifier lỗi, che PII trước khi gửi cho classifier và việc thời
gian phân loại được tính vào deadline của request.
"""

import pytest

from src.services.prompt_classifier import ClassifierOutputError, LLMClassification

APP = "app-routing"
T01_EASY = "Chuyển 2 giờ thành phút"


class FakeClassifier:
    def __init__(self, clock, result=None, *, error=None, latency_ms=0.0):
        self.clock = clock
        self.result = result
        self.error = error
        self.latency_ms = latency_ms
        self.prompts: list[str] = []

    async def classify(self, prompt):
        self.prompts.append(prompt)
        await self.clock.sleep_ms(self.latency_ms)
        if self.error is not None:
            raise self.error
        return self.result


def _label(difficulty, confidence, task_type="reasoning"):
    return LLMClassification(task_type, difficulty, confidence)


async def _route(env, classifier, prompt=T01_EASY, **router_kwargs):
    router = env.make_router(classifier=classifier, **router_kwargs)
    result = await router.route_prompt(env.engineer, APP, prompt)
    return result, router.traces.get(result.request_id)


async def test_confident_llm_label_overrides_rubric(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("hard", 0.9))
    result, trace = await _route(routing_env, classifier)
    # Rubric would label this prompt easy (A1); the classifier label sends it to the hard route.
    assert result.answer == "answer-from-A2"
    assert routing_env.log.order == ["A2"]
    assert (trace.difficulty, trace.difficulty_source) == ("hard", "llm")
    assert (trace.task_type, trace.confidence) == ("reasoning", 0.9)


async def test_label_at_threshold_is_used(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("easy", 0.6, "conversion"))
    result, trace = await _route(routing_env, classifier)
    assert routing_env.log.order == ["A1"]
    assert trace.difficulty_source == "llm" and trace.task_type == "conversion"


@pytest.mark.parametrize(("version", "label", "model"), [("P1", "hard", "A2"), ("P3", "medium", "B1")])
async def test_low_confidence_uses_policy_safe_route(routing_env, version, label, model):
    routing_env.use_policy(version)
    classifier = FakeClassifier(routing_env.clock, _label("easy", 0.4, "conversion"))
    result, trace = await _route(routing_env, classifier)
    assert result.answer == f"answer-from-{model}"
    assert (trace.difficulty, trace.difficulty_source) == (label, "llm_low_confidence")
    assert (trace.task_type, trace.confidence) == ("conversion", 0.4)


@pytest.mark.parametrize(
    "classifier_kwargs",
    [
        {"error": ClassifierOutputError("bad json")},
        {"error": RuntimeError("upstream 500: api_key=sk-test-SECRET-123")},
        {"result": "not a classification"},
    ],
    ids=["invalid-output", "provider-error", "wrong-type"],
)
async def test_classifier_failure_falls_back_to_rubric(routing_env, classifier_kwargs, caplog):
    classifier = FakeClassifier(routing_env.clock, **classifier_kwargs)
    result, trace = await _route(routing_env, classifier)
    assert result.answer == "answer-from-A1"
    assert (trace.difficulty, trace.difficulty_source) == ("easy", "rubric")
    assert trace.task_type is None and trace.confidence is None
    assert "SECRET" not in caplog.text


async def test_classifier_timeout_counts_against_request_deadline(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("hard", 0.95), latency_ms=1_000)
    result, trace = await _route(routing_env, classifier, classifier_timeout_ms=50)
    assert result.answer == "answer-from-A1"
    assert trace.difficulty_source == "rubric"
    # A1 starts after the 50 ms spent waiting for the classifier.
    assert routing_env.log.calls[0].started_ms == 50


async def test_slow_classifier_leaves_less_time_for_fallback(routing_env):
    # Classification uses 300 ms of the 350 ms budget; no 100 ms attempt can start in the remaining 50 ms.
    classifier = FakeClassifier(routing_env.clock, _label("easy", 0.9, "conversion"), latency_ms=300)
    result, trace = await _route(routing_env, classifier, classifier_timeout_ms=400)
    assert result.error_code == "no_route"
    assert routing_env.log.order == []
    assert trace.difficulty_source == "llm"
    assert {skip.reason for skip in trace.skipped} == {"insufficient_time"}


async def test_classifier_receives_redacted_prompt(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("easy", 0.9, "conversion"))
    await _route(routing_env, classifier, "Chuyển 2 giờ thành phút rồi gửi cho mai@example.test token=abc123")
    assert classifier.prompts == ["Chuyển 2 giờ thành phút rồi gửi cho [EMAIL] [SECRET]"]


async def test_classifier_is_skipped_without_external_egress(routing_env):
    routing_env.use_policy("P1", allow_external_egress=False)
    classifier = FakeClassifier(routing_env.clock, _label("hard", 0.9))
    _, trace = await _route(routing_env, classifier)
    assert classifier.prompts == []
    assert trace.difficulty_source == "rubric"


async def test_explicit_model_skips_classifier(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("hard", 0.9))
    router = routing_env.make_router(classifier=classifier)
    result = await router.route_prompt(routing_env.engineer, APP, T01_EASY, model_id="B1")
    assert result.answer == "answer-from-B1"
    assert classifier.prompts == []
    assert router.traces.get(result.request_id).difficulty_source == "explicit"


async def test_access_denied_never_reaches_classifier(routing_env):
    classifier = FakeClassifier(routing_env.clock, _label("hard", 0.9))
    router = routing_env.make_router(classifier=classifier)
    result = await router.route_prompt(routing_env.outsider, APP, T01_EASY)
    assert result.error_code == "access_denied"
    assert classifier.prompts == [] and routing_env.log.order == []


@pytest.mark.parametrize("kwargs", [{"confidence_threshold": 1.1}, {"classifier_timeout_ms": 0}])
def test_router_rejects_invalid_classifier_settings(routing_env, kwargs):
    with pytest.raises(ValueError):
        routing_env.make_router(**kwargs)
