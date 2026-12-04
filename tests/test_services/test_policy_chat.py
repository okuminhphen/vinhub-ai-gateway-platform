import pytest
from langchain_core.messages import AIMessage

from src.models.policy_optimization import ChatInput, PreferenceInput
from src.services.policy_chat import load_policy_advisor_prompt, run_policy_chat


def test_chat_filters_sensitive_data_and_rejects_unknown_tools():
    called = []

    class Fake:
        def invoke(self, messages):
            assert "secret@example.com" not in str(messages)
            called.append(messages)
            return AIMessage(content="", tool_calls=[
                {"name": "activate_policy", "args": {"application_id": "other"}, "id": "bad"},
            ])

    result = run_policy_chat(Fake(), [], "secret@example.com", {})
    assert result.status == "tool_limit"
    assert len(called) == 3


def test_chat_does_not_return_unverified_model_claims():
    class Fake:
        def invoke(self, _messages):
            return AIMessage(content="Policy XYZ saves 90 USD.")

    result = run_policy_chat(Fake(), [], "Optimize", {})
    assert "90" not in result.answer
    assert "XYZ" not in result.answer


def test_advisor_input_is_bounded():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ChatInput(message="x" * 4001)
    with pytest.raises(ValidationError):
        PreferenceInput(expected_version=0, confirmed=True, cost_limit_usd="0")



def test_chat_provider_timeout_reports_unavailable_without_leaking_payload():
    class Broken:
        def invoke(self, _messages):
            raise TimeoutError("fixture@example.test")

    result = run_policy_chat(Broken(), [], "Optimize", {})
    assert result.status == "model_unavailable"
    assert "fixture@example.test" not in result.answer


def test_chat_uses_the_versioned_advisor_prompt():
    class Fake:
        def invoke(self, messages):
            assert messages[0].type == "system"
            assert messages[0].content == load_policy_advisor_prompt()
            assert "prepare_policy_proposal" in messages[0].content
            return AIMessage(content="")

    assert run_policy_chat(Fake(), [], "Optimize", {}).status == "ok"


@pytest.mark.parametrize(("model", "options"), [
    ("gpt-5-nano-2025-08-07", {"max_tokens": 1024, "reasoning_effort": "minimal", "use_temperature": False}),
    ("gpt-5.4-mini", {"max_tokens": 1024, "reasoning_effort": "none", "use_temperature": False}),
    ("o4-mini", {"max_tokens": 1024, "reasoning_effort": "low", "use_temperature": False}),
    ("gpt-4o-mini", {"max_tokens": 450}),
])
def test_advisor_model_configuration(model, options):
    from src.services.policy_chat import advisor_model_options

    assert advisor_model_options(model) == options


def test_llm_temperature_is_only_omitted_for_explicit_opt_out(monkeypatch):
    from src.services import llm

    monkeypatch.setattr(llm, "ChatOpenAI", dict)
    assert llm.get_llm("classify")["temperature"] == 0.0
    configured = llm.get_llm("classify", use_temperature=False, reasoning_effort="minimal")
    assert "temperature" not in configured
    assert configured["reasoning_effort"] == "minimal"
