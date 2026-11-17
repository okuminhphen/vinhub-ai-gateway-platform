"""Shared fixtures — mock LLM qua injection, KHÔNG gọi API thật.

Vì sao tồn tại: graph v2 nhận reason_fn/generate_fn injectable nên test
không cần monkeypatch ChatOpenAI — mock đúng tầng (tại seam), phần graph
được test thật 100%.
"""

import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from src.agents.graph import build_graph
from src.models.schemas import AgentDecision, FinalAnswer


@pytest.fixture
def f04_samples():
    """Synthetic trace, caller scope, and prices shared by the F04 tests."""
    path = Path(__file__).parent / "fixtures" / "f04_traces.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def f04_store(f04_samples):
    from src.services.observability import InMemoryTraceStore, ingest_trace

    store = InMemoryTraceStore()
    for trace in f04_samples["traces"]:
        ingest_trace(store, trace)
    return store


@pytest.fixture
def f04_pricing(f04_samples):
    from src.models.observability import ModelPrice
    from src.services.observability import VersionedPricing

    return VersionedPricing(tuple(ModelPrice.model_validate(price) for price in f04_samples["prices"]))


@pytest.fixture
def f04_quality(f04_samples):
    from src.models.observability import QualityScore

    return tuple(QualityScore.model_validate(score) for score in f04_samples["quality"])


@pytest.fixture
def f04_admin(f04_samples):
    from src.services.observability_access import CallerContext

    return CallerContext.model_validate(f04_samples["callers"]["admin"])


@pytest.fixture
def f04_clock():
    class FixtureClock:
        now = datetime(2026, 11, 16, 7, tzinfo=UTC)

        def __call__(self):
            return self.now

    return FixtureClock()


@pytest.fixture
def f04_alert_monitor(f04_store, f04_pricing, f04_clock):
    from src.services.observability import AlertMonitor

    return AlertMonitor(f04_store, f04_pricing, f04_clock)


@pytest_asyncio.fixture
async def f04_http_client(f04_samples, f04_store, f04_pricing, f04_quality, f04_alert_monitor, monkeypatch):
    from fastapi import Header

    from src.api.observability import (
        ObservabilitySources,
        get_caller,
    )
    from src.services.observability_access import CallerContext

    def fixture_caller(authorization: str | None = Header(default=None)):
        name = authorization.removeprefix("Bearer ") if authorization and authorization.startswith("Bearer ") else ""
        caller = f04_samples["callers"].get(name)
        return CallerContext.model_validate(caller) if caller is not None else None

    sources = ObservabilitySources(
        f04_store, f04_pricing, frozenset(f04_samples["applications"]), f04_quality, f04_alert_monitor
    )
    monkeypatch.setitem(app.dependency_overrides, get_caller, fixture_caller)
    monkeypatch.setattr(app.state, "observability_sources", sources, raising=False)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


class ScriptedReasoner:
    """Reason giả định — phát lần lượt các decision cho sẵn, đếm số lần gọi."""

    def __init__(self, decisions: list[AgentDecision]):
        self.decisions = list(decisions)
        self.calls = 0

    async def __call__(self, state) -> AgentDecision:
        self.calls += 1
        if not self.decisions:
            raise AssertionError("ScriptedReasoner hết decision — graph loop nhiều hơn dự kiến")
        return self.decisions.pop(0)


class AlwaysToolReasoner:
    """Luôn đòi gọi tool — dùng test escape hatch max_iterations."""

    def __init__(self):
        self.calls = 0

    async def __call__(self, state) -> AgentDecision:
        self.calls += 1
        return AgentDecision(
            thought=f"vòng {self.calls}: vẫn cần thêm dữ kiện",
            action="tool",
            tool_name="search_knowledge",
            tool_args={"query": state.get("query", "")},
            enough_data=False,
        )


async def fake_generate(state, partial: bool = False) -> FinalAnswer:
    """Generate giả định — gói tool trace + human decisions vào câu trả lời."""
    trace = state.get("tool_trace", [])
    outputs = "; ".join(f"{t['tool']}={t['output']}" for t in trace) or "no-tools"
    humans = "; ".join(f"human:{h['decision']}" for h in state.get("human_decisions", [])) or "human:none"
    return FinalAnswer(
        answer=f"FAKE ANSWER for {state.get('query', '')!r}. tools: {outputs}. {humans}.",
        confidence=0.9,
        used_tools=[t["tool"] for t in trace],
    )


@pytest_asyncio.fixture
async def client():
    """Async HTTP client for testing API endpoints."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac


@pytest_asyncio.fixture
def mock_llm():
    """Mock LLM to avoid calling OpenAI during tests."""
    mock = AsyncMock()
    mock.ainvoke.return_value = AsyncMock(content="Mocked LLM response")
    return mock


def make_test_graph(reasoner, max_iterations: int = 8, checkpointer=None):
    """Build graph với LLM giả — helper dùng chung các test agent."""
    return build_graph(
        reason_fn=reasoner,
        generate_fn=fake_generate,
        max_iterations=max_iterations,
        checkpointer=checkpointer if checkpointer is not None else MemorySaver(),
    )


# Import cuối file để tránh circular import khi conftest được load sớm.
from src.main import app  # noqa: E402


@pytest.fixture
def f05_samples():
    directory = Path(__file__).parent / "fixtures" / "f05"
    return {
        name: json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("datasets", "configs", "prices", "results", "gate_scenarios")
    }
