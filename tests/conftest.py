"""Shared fixtures — mock LLM qua injection, KHÔNG gọi API thật.

Vì sao tồn tại: graph v2 nhận reason_fn/generate_fn injectable nên test
không cần monkeypatch ChatOpenAI — mock đúng tầng (tại seam), phần graph
được test thật 100%.
"""

import asyncio
import heapq
import itertools
import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import MemorySaver

from src.agents.graph import build_graph
from src.api.admin_policy import get_catalog_verifier
from src.models.routing import CallerContext, ModelCandidate, PolicySnapshot
from src.models.schemas import AgentDecision, FinalAnswer
from tests.fixtures.f03_catalog import successful_verifier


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
        f04_store, f04_pricing, frozenset(f04_samples["applications"]).__contains__, f04_quality, f04_alert_monitor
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


@pytest.fixture(autouse=True)
def login_throttling_off(monkeypatch):
    """Test dùng chung app nên bộ đếm đăng nhập cộng dồn giữa các test. Tắt mặc định;
    test của LoginGuard tự đặt ngưỡng và tạo guard riêng."""
    from src.config import get_settings
    from src.main import app as main_app

    settings = get_settings()
    # Most TestClients run separate event loops. Redis tests opt in to their isolated URL.
    monkeypatch.setenv("REDIS_URL", "")
    monkeypatch.setattr(settings, "redis_url", "")
    for name in ("auth_login_per_ip_per_minute", "auth_login_per_email_per_minute", "auth_lockout_failures"):
        # Fixtures PostgreSQL clear the settings cache and some tests spawn a backend.
        monkeypatch.setenv(name.upper(), "0")
        monkeypatch.setattr(settings, name, 0)
    if getattr(main_app.state, "login_guard", None) is not None:
        monkeypatch.delattr(main_app.state, "login_guard")


@pytest.fixture
def mock_catalog_verification(monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, get_catalog_verifier, successful_verifier)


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


# ---------------------------------------------------------------------------
# F01 — fixture định tuyến prompt (T003)
#
# Đồng hồ và bộ chờ dùng chung một trục thời gian giả lập: không ngủ thật,
# phân biệt được mốc 39/40 ms. Provider spy ghi model, thời điểm và payload
# thực nhận (chỉ dữ liệu tổng hợp) rồi phát kết quả theo kịch bản.
# ---------------------------------------------------------------------------


class VirtualClock:
    """Clock đơn điệu giả lập (ms) thoả giao diện Clock của F01.

    `wait_ms` là bộ điều khiển thời gian: chạy các task đang sẵn sàng, rồi
    nhảy tới mốc hẹn giờ sớm nhất. Kết quả đến đúng hạn hoặc muộn hơn bị
    coi là hết hạn (deadline thắng khi trùng mốc).
    """

    _SETTLE_ROUNDS = 20

    def __init__(self, start_ms: float = 0.0):
        self._now = float(start_ms)
        self._timers: list[tuple[float, int, asyncio.Future]] = []
        self._seq = itertools.count()

    def now_ms(self) -> float:
        return self._now

    def advance(self, ms: float) -> None:
        """Tiêu thời gian cho công đoạn đồng bộ (vd chuẩn bị payload)."""
        self._now += ms

    async def sleep_ms(self, ms: float) -> None:
        if ms <= 0:
            return
        fut = asyncio.get_running_loop().create_future()
        heapq.heappush(self._timers, (self._now + ms, next(self._seq), fut))
        await fut

    async def _settle(self) -> None:
        for _ in range(self._SETTLE_ROUNDS):
            await asyncio.sleep(0)

    async def wait_ms(self, task: asyncio.Task, timeout_ms: float) -> bool:
        deadline = self._now + max(timeout_ms, 0)
        while True:
            await self._settle()
            if task.done():
                return True
            while self._timers and self._timers[0][2].done():
                heapq.heappop(self._timers)
            if not self._timers or self._timers[0][0] >= deadline:
                self._now = max(self._now, deadline)
                return False
            wake_at, _, fut = heapq.heappop(self._timers)
            self._now = wake_at
            fut.set_result(None)


@dataclass(frozen=True)
class ProviderScenario:
    """Kịch bản một model: ok | timeout | timeout_error | error.

    - ok: trả `answer` sau `latency_ms`.
    - timeout: không trả trong hạn; nếu `late_ms` có giá trị thì vẫn phát
      phản hồi muộn tại mốc đó (kể cả sau tín hiệu hủy).
    - timeout_error: adapter tự báo ProviderTimeoutError sau `latency_ms`.
    - error: lỗi chưa phân loại sau `latency_ms`, kèm chuỗi lỗi chứa bí mật mẫu.
    - call_error: adapter báo ProviderCallError loại `failure` sau `latency_ms`.
    """

    kind: str = "ok"
    latency_ms: float = 10
    answer: str | None = None
    late_ms: float | None = None
    error_message: str = "upstream 500: api_key=sk-test-SECRET-123"
    failure: str | None = None


@dataclass
class ProviderCall:
    model_id: str
    provider_id: str
    payload: str
    started_ms: float


@dataclass
class ProviderDelivery:
    model_id: str
    at_ms: float
    answer: str


@dataclass
class ProviderLog:
    calls: list[ProviderCall] = field(default_factory=list)
    deliveries: list[ProviderDelivery] = field(default_factory=list)

    @property
    def order(self) -> list[str]:
        return [c.model_id for c in self.calls]

    def payloads(self, model_id: str) -> list[str]:
        return [c.payload for c in self.calls if c.model_id == model_id]


class ProviderSpy:
    """Adapter giả lập của một provider, ghi lượt thực nhận vào log chung."""

    def __init__(self, provider_id: str, clock: VirtualClock, log: ProviderLog, scenarios: dict):
        self.provider_id = provider_id
        self._clock = clock
        self._log = log
        self._scenarios = scenarios
        self.on_invoke = None

    async def invoke(self, model_id: str, payload: str) -> str:
        from src.services.prompt_routing import ProviderTimeoutError

        self._log.calls.append(ProviderCall(model_id, self.provider_id, payload, self._clock.now_ms()))
        if self.on_invoke is not None:
            self.on_invoke(model_id)
        scenario = self._scenarios.get(model_id, ProviderScenario())
        answer = scenario.answer if scenario.answer is not None else f"answer-from-{model_id}"

        if scenario.kind == "ok":
            await self._clock.sleep_ms(scenario.latency_ms)
            self._log.deliveries.append(ProviderDelivery(model_id, self._clock.now_ms(), answer))
            return answer
        if scenario.kind == "timeout_error":
            await self._clock.sleep_ms(scenario.latency_ms)
            raise ProviderTimeoutError("adapter timeout")
        if scenario.kind == "call_error":
            from src.services.prompt_routing import ProviderCallError

            await self._clock.sleep_ms(scenario.latency_ms)
            raise ProviderCallError(scenario.failure)
        if scenario.kind == "error":
            await self._clock.sleep_ms(scenario.latency_ms)
            raise RuntimeError(scenario.error_message)
        if scenario.kind == "timeout":
            if scenario.late_ms is None:
                await self._clock.sleep_ms(10_000_000)
                raise AssertionError("provider treo không được chờ tới cùng")
            wake_at = self._clock.now_ms() + scenario.late_ms
            try:
                await self._clock.sleep_ms(scenario.late_ms)
            except asyncio.CancelledError:
                # Provider không xác nhận hủy: vẫn gửi phản hồi muộn đúng mốc.
                await self._clock.sleep_ms(wake_at - self._clock.now_ms())
            self._log.deliveries.append(ProviderDelivery(model_id, self._clock.now_ms(), answer))
            return answer
        raise AssertionError(f"kịch bản không hỗ trợ: {scenario.kind}")


# Danh mục thử theo spec F01: A1 (ngoài, provider A), A2 (nội bộ), B1 (ngoài, provider B).
F01_MODELS = (
    ModelCandidate("A1", "provider-a", external=True, max_latency_ms=100, cost_units=30),
    ModelCandidate("A2", "provider-a-internal", external=False, max_latency_ms=100, cost_units=30),
    ModelCandidate("B1", "provider-b", external=True, max_latency_ms=100, cost_units=30),
)

F01_APP = "app-routing"
F01_OTHER_APP = "app-other"

_P1_ROUTES = {"easy": ("A1", "B1", "A2"), "medium": ("A2", "B1", "A1"), "hard": ("A2", "B1", "A1")}


def make_f01_policy(version: str = "P1", *, model_overrides: dict | None = None, **overrides) -> PolicySnapshot:
    """Dựng P1/P2/P3 theo spec. model_overrides đổi cost/latency của từng model."""
    routes = dict(_P1_ROUTES)
    uncertain = "hard"
    if version == "P2":
        routes["easy"] = ("B1", "A1", "A2")
    elif version == "P3":
        routes["medium"] = ("B1", "A2", "A1")
        uncertain = "medium"
    models = tuple(replace(m, **(model_overrides or {}).get(m.model_id, {})) for m in F01_MODELS)
    kwargs = dict(
        version=version,
        app_id=F01_APP,
        models=models,
        routes=routes,
        uncertain_difficulty=uncertain,
        max_latency_ms=350,
        max_cost_units=100,
    )
    kwargs.update(overrides)
    return PolicySnapshot(**kwargs)


class RoutingEnv:
    """Gói clock, provider spy, policy và danh tính cho test F01."""

    def __init__(self):
        self.clock = VirtualClock()
        self.log = ProviderLog()
        self.scenarios: dict[str, ProviderScenario] = {}
        self.providers = {
            pid: ProviderSpy(pid, self.clock, self.log, self.scenarios)
            for pid in ("provider-a", "provider-a-internal", "provider-b")
        }
        self.policies: dict[str, PolicySnapshot] = {F01_APP: make_f01_policy("P1")}
        self.engineer = CallerContext("eng-1", "ai_engineer", frozenset({F01_APP}))
        self.outsider = CallerContext("eng-2", "ai_engineer", frozenset({F01_OTHER_APP}))
        self.admin = CallerContext("admin-1", "admin", system_wide=True)
        self._ids = itertools.count(1)

    def script(self, model_id: str, kind: str = "ok", **kwargs) -> None:
        self.scenarios[model_id] = ProviderScenario(kind=kind, **kwargs)

    def use_policy(self, version: str = "P1", **kwargs) -> PolicySnapshot:
        policy = make_f01_policy(version, **kwargs)
        self.policies[F01_APP] = policy
        return policy

    def make_router(self, **kwargs):
        from src.services.prompt_routing import PromptRouter

        kwargs.setdefault("id_factory", lambda: f"req-{next(self._ids)}")
        return PromptRouter(providers=self.providers, policies=self.policies, clock=self.clock, **kwargs)


@pytest.fixture
def routing_env() -> RoutingEnv:
    return RoutingEnv()


# Import cuối file để tránh circular import khi conftest được load sớm.
from src.main import app  # noqa: E402


@pytest.fixture
def f05_samples():
    directory = Path(__file__).parent / "fixtures" / "f05"
    return {
        name: json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("datasets", "configs", "prices", "results", "gate_scenarios")
    }
pytest_plugins = ("tests.fixtures.postgres",)
