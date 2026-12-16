import pytest
from langchain_core.messages import AIMessage

from src.evaluation.advisor.chat import (
    _grounded_answer,
    load_policy_advisor_prompt,
    read_routing_metrics,
    run_policy_chat,
)
from src.models.policy_optimization import ChatInput, PreferenceInput


def test_context_answers_from_jev_weights_and_measured_model_usage():
    reply = _grounded_answer({"read_policy_context": {
        "smart_routing": {
            "strategy": "cost_optimized", "weights": {"suitability": 0.30, "cost": 0.55, "latency": 0.15},
            "allowed_models": ["GPT-5 nano", "GPT-OSS"], "explicit_fallback_models": ["GPT-OSS"],
            "max_estimated_cost_usd": "0.0002",
        },
        "model_evidence": {"model": "GPT-OSS", "requests": 4, "selected_requests": 3, "successful_requests": 2},
    }})
    assert "Ưu tiên chi phí" in reply and "cost_optimized" not in reply and "0.30" not in reply
    assert "GPT-5 nano, GPT-OSS" in reply and "Dự phòng ưu tiên: GPT-OSS" in reply
    assert "4 trace" in reply and "3 lần" in reply and "2 lần" in reply
    assert "hard" not in reply
    assert "difficulty" not in read_routing_metrics.model_json_schema()["properties"]
    assert read_routing_metrics(difficulty="hard").difficulty == "hard"


def test_chat_filters_sensitive_data_and_rejects_unknown_tools():
    called = []

    class Fake:
        def invoke(self, messages, *, tool_choice):
            assert "secret@example.com" not in str(messages)
            called.append(messages)
            return AIMessage(content="", tool_calls=[
                {"name": "activate_policy", "args": {"application_id": "other"}, "id": "bad"},
            ])

    result = run_policy_chat(Fake(), [], "secret@example.com", {})
    assert result.status == result.outcome == "no_tool"
    assert len(called) == 3


def test_chat_does_not_return_unverified_model_claims():
    class Fake:
        def invoke(self, _messages, *, tool_choice):
            return AIMessage(content="Policy XYZ saves 90 USD.")

    result = run_policy_chat(Fake(), [], "Optimize", {})
    assert result.status == result.outcome == "no_tool"
    assert "90" not in result.answer
    assert "XYZ" not in result.answer


def test_advisor_input_is_bounded():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ChatInput(message="x" * 4001)
    with pytest.raises(ValidationError):
        PreferenceInput(expected_version=0, confirmed=True, cost_limit_usd="0")



def test_chat_provider_timeout_reports_unavailable_without_leaking_payload():
    class Broken:
        def invoke(self, _messages, *, tool_choice):
            raise TimeoutError("fixture@example.test")

    result = run_policy_chat(Broken(), [], "Optimize", {})
    assert result.status == "model_unavailable"
    assert "fixture@example.test" not in result.answer


def test_chat_uses_the_versioned_advisor_prompt():
    class Fake:
        def invoke(self, messages, *, tool_choice):
            assert messages[0].type == "system"
            assert messages[0].content == load_policy_advisor_prompt()
            assert "prepare_policy_proposal" in messages[0].content
            return AIMessage(content="")

    assert run_policy_chat(Fake(), [], "Optimize", {}).status == "no_tool"


@pytest.mark.parametrize(("model", "options"), [
    ("gpt-5-nano-2025-08-07", {"max_tokens": 1024, "reasoning_effort": "minimal", "use_temperature": False}),
    ("gpt-5.4-mini", {"max_tokens": 1024, "reasoning_effort": "none", "use_temperature": False}),
    ("o4-mini", {"max_tokens": 1024, "reasoning_effort": "low", "use_temperature": False}),
    ("gpt-4o-mini", {"max_tokens": 450}),
])
def test_advisor_model_configuration(model, options):
    from src.evaluation.advisor.chat import advisor_model_options

    assert advisor_model_options(model) == options


def test_llm_temperature_is_only_omitted_for_explicit_opt_out(monkeypatch):
    from src.evaluation import llm
    monkeypatch.setattr(llm, "ChatOpenAI", dict)
    assert llm.get_llm("classify")["temperature"] == 0.0
    configured = llm.get_llm("classify", use_temperature=False, reasoning_effort="minimal")
    assert "temperature" not in configured
    assert configured["reasoning_effort"] == "minimal"

@pytest.mark.parametrize(("data", "expected_outcome", "expected_reason"), [
    ({"reason": "no_supported_signal"}, "no_signal", "no_supported_signal"),
    ({"reason": "pending_draft_exists"}, "blocked", "pending_draft_exists"),
    ({"proposal_id": "prop_1", "mode": "optimize"}, "proposal_ready", None),
])
def test_chat_reports_grounded_outcome_and_requires_first_tool(data, expected_outcome, expected_reason):
    choices = []

    class Fake:
        def invoke(self, messages, *, tool_choice):
            choices.append(tool_choice)
            if messages[-1].type == "tool":
                return AIMessage(content="Ignored model text")
            return AIMessage(content="", tool_calls=[
                {"name": "prepare_policy_proposal", "args": {"mode": "optimize"}, "id": "test_call"},
            ])

    result = run_policy_chat(Fake(), [], "Tối ưu policy", {"prepare_policy_proposal": lambda **_: data})
    assert result.status == "ok"
    assert result.outcome == expected_outcome
    assert result.reason == expected_reason
    assert result.tools == ["prepare_policy_proposal"]
    assert choices == ["required", "auto"]


def test_advisor_declines_off_topic_without_running_other_tools():
    class Fake:
        def invoke(self, _messages, *, tool_choice):
            return AIMessage(content="Here is a story.", tool_calls=[
                {"name": "read_policy_context", "args": {}, "id": "read"},
                {"name": "decline_off_topic", "args": {}, "id": "decline"},
            ])

    result = run_policy_chat(Fake(), [], "Kể chuyện về mèo.", {
        "read_policy_context": lambda: pytest.fail("Off-topic request must not read policy data"),
    })
    assert result.outcome == "answered"
    assert "Routing Policy và Guardrail Policy" in result.answer
    assert "story" not in result.answer


def test_advisor_lists_only_safe_guardrail_details():
    answer = _grounded_answer({"read_guardrail_context": {"policies": [
        {"name": "Support", "version": "guardrail_v2", "protections": ["Che PII", "Lọc nội dung"]},
    ]}})
    assert answer == "Guardrail đang áp dụng: Support (guardrail_v2) · Che PII, Lọc nội dung."
    assert "chưa có" in _grounded_answer({"read_guardrail_context": {"policies": []}})


def test_advisor_explains_previous_smart_routing_recommendation():
    answer = _grounded_answer({"explain_policy_recommendation": {"previous_proposal": {
        "status": "proposed", "mode": "optimize", "evidence": {"smart_routing_signal": {
            "signal": "latency", "sample_count": 23, "observed_p95_ms": 2400, "candidate_p95_ms": 1000,
        }},
    }}})
    assert "23" in answer and "2400" in answer and "1000" in answer
    stale = _grounded_answer({"explain_policy_recommendation": {"previous_proposal": {"status": "stale"}}})
    assert "không còn cập nhật" in stale


def test_advisor_explains_single_model_policy_without_inventing_recommendation():
    answer = _grounded_answer({"explain_policy_recommendation": {
        "smart_routing": {"allowed_models": ["gpt-5.6-luna"]},
    }})
    assert "chỉ cho phép gpt-5.6-luna" in answer
