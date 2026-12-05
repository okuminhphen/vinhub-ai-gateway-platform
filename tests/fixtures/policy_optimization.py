from langchain_core.messages import AIMessage


class PolicyToolModel:
    def __init__(self, mode="bootstrap"):
        self.mode = mode
        self.calls = 0

    def invoke(self, messages, *, tool_choice):
        self.calls += 1
        assert "fixture@example.test" not in str(messages)
        if messages[-1].type == "tool":
            return AIMessage(content="untrusted narrative")
        return AIMessage(content="", tool_calls=[
            {"name": "prepare_policy_proposal", "args": {"mode": self.mode}, "id": "fixture_call"},
        ])

