"""Integration test F01 — gọi dịch vụ thật, quan sát tại biên provider giả lập.

Mỗi ca kiểm tra đồng thời kết quả cuối, call log độc lập của adapter và
trace đã lọc. [Quickstart](specs/002-f01-prompt-routing/quickstart.md)
"""

import pytest

APP = "app-routing"
T01_EASY = "Chuyển 2 giờ thành phút"
T02_HARD = "So sánh hai phương án triển khai theo chi phí, độ trễ và rủi ro; đề xuất một phương án kèm lập luận"
T04_UNCERTAIN = "Hãy đánh giá phương án này"
T12_MEDIUM = "Trích tên từ danh sách Lan, Minh, An rồi sắp xếp tên theo bảng chữ cái"


async def _route(env, prompt, router=None, caller=None):
    router = router or env.make_router()
    result = await router.route_prompt(caller or env.engineer, APP, prompt)
    return result, router.traces.get(result.request_id)


class TestUS1SelectByDifficultyAndPolicy:
    """T01–T04, T12 — SC-001."""

    async def test_t01_easy_calls_only_a1(self, routing_env):
        result, trace = await _route(routing_env, T01_EASY)
        assert result.answer == "answer-from-A1"
        assert routing_env.log.order == ["A1"]
        assert (trace.difficulty, trace.policy_version) == ("easy", "P1")

    async def test_t02_hard_calls_only_a2(self, routing_env):
        result, trace = await _route(routing_env, T02_HARD)
        assert result.answer == "answer-from-A2"
        assert routing_env.log.order == ["A2"]
        assert trace.difficulty == "hard" and trace.difficulty_source == "rubric"

    async def test_t03_policy_switch_changes_route_per_request(self, routing_env):
        router = routing_env.make_router()
        routing_env.use_policy("P2")
        r_p2, t_p2 = await _route(routing_env, T01_EASY, router)
        routing_env.use_policy("P1")
        r_p1, t_p1 = await _route(routing_env, T01_EASY, router)
        assert (r_p2.answer, r_p1.answer) == ("answer-from-B1", "answer-from-A1")
        assert routing_env.log.order == ["B1", "A1"]
        assert (t_p2.policy_version, t_p2.difficulty) == ("P2", "easy")
        assert (t_p1.policy_version, t_p1.difficulty) == ("P1", "easy")

    @pytest.mark.parametrize(("version", "label", "model"), [("P1", "hard", "A2"), ("P3", "medium", "B1")])
    async def test_t04_uncertain_uses_policy_safe_route(self, routing_env, version, label, model):
        routing_env.use_policy(version)
        result, trace = await _route(routing_env, T04_UNCERTAIN)
        assert result.answer == f"answer-from-{model}"
        assert routing_env.log.order == [model]
        assert (trace.difficulty, trace.difficulty_source, trace.policy_version) == (label, "policy_uncertain", version)

    async def test_t04_p3_keeps_hard_route_on_a2(self, routing_env):
        routing_env.use_policy("P3")
        result, trace = await _route(routing_env, T02_HARD)
        assert result.answer == "answer-from-A2" and trace.difficulty == "hard"

    async def test_t12_medium_keeps_its_own_label(self, routing_env):
        result, trace = await _route(routing_env, T12_MEDIUM)
        assert result.answer == "answer-from-A2"
        assert routing_env.log.order == ["A2"]
        assert trace.difficulty == "medium"

    async def test_suite_reaches_three_models_on_two_external_providers(self, routing_env):
        router = routing_env.make_router()
        await _route(routing_env, T01_EASY, router)
        await _route(routing_env, T02_HARD, router)
        routing_env.use_policy("P2")
        await _route(routing_env, T01_EASY, router)
        called = {(c.model_id, c.provider_id) for c in routing_env.log.calls}
        assert {m for m, _ in called} == {"A1", "A2", "B1"}
        assert len({p for _, p in called}) == 3
