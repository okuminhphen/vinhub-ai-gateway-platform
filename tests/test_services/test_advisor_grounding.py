from langchain_core.messages import AIMessage

from src.evaluation.advisor.chat import run_policy_chat


class OneTool:
    def __init__(self, name, args):
        self.name = name
        self.args = args

    def invoke(self, messages, *, tool_choice):
        if tool_choice == "auto":
            return AIMessage(content="Ignore this text")
        return AIMessage(content="", tool_calls=[{"name": self.name, "args": self.args, "id": "call_test"}])


def test_hard_fallback_answer_uses_active_model_names_and_scoped_trace_evidence():
    def read_context(model_ref):
        assert model_ref == "GPT-5.4 mini"
        return {
            "effective": {"version": "policy_v23"},
            "active_rules": [{"task_type": "default", "difficulty": "hard",
                              "primary_model": "GPT-5.4", "fallback_models": ["GPT-OSS 120B"]}],
            "fallback_on": ["timeout", "rate_limit"],
            "model_evidence": {"model": "GPT-5.4 mini", "requests": 0, "truncated": False},
        }

    result = run_policy_chat(OneTool("read_policy_context", {"model_ref": "GPT-5.4 mini"}), [], "Why?", {
        "read_policy_context": read_context,
    })
    assert result.outcome == "answered"
    assert "GPT-5.4" in result.answer and "GPT-OSS 120B" in result.answer
    assert "Chưa thấy trace" in result.answer and "GPT-5.4 mini" in result.answer
    assert "timeout" in result.answer


def test_filtered_metrics_answer_reports_error_rate_and_coverage():
    filters = {"difficulty": "hard", "model_id": "model_nano", "days": 7}
    result = run_policy_chat(OneTool("read_routing_metrics", filters), [], "Metrics?", {
        "read_routing_metrics": lambda **args: {
            "filters": args, "requests": 4, "error_counts": {"TIMEOUT": 1},
            "cost_coverage": 2, "latency_coverage": 3, "cost_usd": "0.0025", "p95_ms": 832,
        },
    })
    assert result.outcome == "answered"
    assert all(value in result.answer for value in ("hard", "model_nano", "4 request", "25.0%", "2/4", "3/4"))

    assert "0.0025 USD" in result.answer and "832 ms" in result.answer
