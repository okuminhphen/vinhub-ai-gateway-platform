"""Nghiệm thu F05: benchmark hai chiến lược, regression gate, chia sẻ báo cáo, tích hợp F03."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.models.evaluation import (
    FIXED,
    ROUTING,
    CaseOutcome,
    CriteriaCreate,
    DatasetCreate,
    EvalCase,
    RunCreate,
)
from src.models.policy import (
    ActivateRequest,
    Actor,
    ModelCreate,
    PolicyDraft,
    PolicyUpdate,
    PriceInput,
    ProviderCreate,
    RoutingRule,
)
from src.services.activation import ActivationService
from src.services.catalog import CatalogService
from src.services.evaluation import EvaluationService, mask_pii
from src.services.monitoring import StaticAppAccess
from src.services.policy import PolicyService
from src.services.policy_store import PolicyError, PolicyStore

NOW = datetime(2026, 11, 17, 8, 0, tzinfo=UTC)
ADMIN = Actor(id="admin_1", role="platform_admin")
ENG_A = Actor(id="eng_a", role="ai_engineer")
ENG_B = Actor(id="eng_b", role="ai_engineer")

CASES = [
    EvalCase(id="c1", prompt="2+2?", reference="4", task_type="qa", difficulty="easy"),
    EvalCase(id="c2", prompt="capital of France?", reference="paris", task_type="qa", difficulty="easy"),
    EvalCase(id="c3", prompt="prove it", reference="qed", task_type="reasoning", difficulty="hard"),
]


class ScriptedStrategy:
    def __init__(self, outcomes: dict[str, CaseOutcome | Exception]):
        self.outcomes = outcomes
        self.seen: list[str] = []

    async def run(self, case):
        self.seen.append(case.id)
        out = self.outcomes[case.id]
        if isinstance(out, Exception):
            raise out
        return out


class Factory:
    def __init__(self):
        self.fixed_s = ScriptedStrategy({})
        self.routing_s = ScriptedStrategy({})

    def fixed(self, model_id):
        return self.fixed_s

    def routing(self, snapshot):
        return self.routing_s


def ok(answer, model="m_fast", cost="0.01", latency=100, safe=True):
    return CaseOutcome(answer=answer, model_id=model, cost_usd=Decimal(cost), latency_ms=latency, safe=safe)


class Env:
    def __init__(self):
        self.store = PolicyStore(clock=lambda: NOW)
        self.catalog = CatalogService(self.store)
        self.policies = PolicyService(self.store, self.catalog)
        self.factory = Factory()
        self.access = StaticAppAccess({"eng_a": {"app_a"}, "eng_b": {"app_b"}})
        self.activation = None
        self.ev = EvaluationService(
            self.store, self.access, self.factory,
            candidate_snapshot=lambda v: self.activation.get_candidate_snapshot(v),
        )
        self.activation = ActivationService(self.store, self.policies, self.ev)

        prov = self.catalog.create_provider(ADMIN, ProviderCreate(name="P", base_url="u", secret_ref="K"))
        price = PriceInput(price_in=Decimal(1), price_out=Decimal(2))
        ids = [
            self.catalog.create_model(ADMIN, ModelCreate(provider_id=prov.id, model_name=n, price=price)).id
            for n in ("fast", "balanced", "strong")
        ]
        f, b, s = ids
        self.policy = self.policies.create_policy(ADMIN, PolicyDraft(name="P", rules=[
            RoutingRule(difficulty="easy", primary_model=f, fallback_models=(b,)),
            RoutingRule(difficulty="medium", primary_model=b, fallback_models=(s,)),
            RoutingRule(difficulty="hard", primary_model=s, fallback_models=(b,)),
        ]))
        self.dev = self.ev.create_dataset(ADMIN, DatasetCreate(name="dev", version="1", cases=CASES))
        self.held = self.ev.create_dataset(ADMIN, DatasetCreate(name="held", version="1", kind="held_out", cases=CASES))
        self.criteria = self.ev.register_criteria(ADMIN, CriteriaCreate(
            version="c1", min_quality=0.8, max_total_cost_usd=Decimal("1"), max_avg_latency_ms=500, validity_hours=2,
        ))

    def script_good(self):
        self.factory.routing_s.outcomes = {"c1": ok("4"), "c2": ok("Paris"), "c3": ok("QED", model="m_strong", cost="0.2")}
        self.factory.fixed_s.outcomes = {"c1": ok("4", model="m_big", cost="0.3"), "c2": ok("Paris", model="m_big", cost="0.3"), "c3": ok("QED", model="m_big", cost="0.3")}

    def regression(self, version=None, dataset=None):
        return RunCreate(kind="regression", dataset_id=(dataset or self.held).id,
                         policy_version=version or self.policy.version, criteria_version="c1")


@pytest.fixture
def env():
    return Env()


async def test_benchmark_runs_both_strategies_on_same_cases(env):
    env.script_good()
    env.factory.routing_s.outcomes["c2"] = CaseOutcome(error_code="timeout")  # ca lỗi provider
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m_big"))
    assert run.status == "completed"
    assert env.factory.fixed_s.seen == env.factory.routing_s.seen == ["c1", "c2", "c3"]
    assert set(run.results) == {FIXED, ROUTING}
    routing = run.results[ROUTING]
    assert routing.success_rate == pytest.approx(2 / 3) and routing.quality == 1.0
    failed = next(c for c in run.cases if c.strategy == ROUTING and c.case_id == "c2")
    assert not failed.success and failed.error_code == "timeout"  # ca lỗi vẫn hiện trong báo cáo
    assert run.results[FIXED].total_cost_usd == Decimal("0.9")
    assert run.config_hash == env.policy.snapshot.config_hash and run.baseline_model_id == "m_big"


async def test_missing_measurements_are_na_not_zero(env):
    env.factory.routing_s.outcomes = {c.id: CaseOutcome(answer="x", model_id="m") for c in CASES}
    env.factory.fixed_s.outcomes = env.factory.routing_s.outcomes
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m"))
    r = run.results[ROUTING]
    assert r.total_cost_usd is None and r.avg_latency_ms is None and r.safety_rate is None
    assert r.cost_coverage == 0 and r.latency_coverage == 0


async def test_strategy_exception_becomes_failed_case_not_crash(env):
    env.script_good()
    env.factory.routing_s.outcomes["c3"] = RuntimeError("boom api_key=sk-secret")
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m"))
    bad = next(c for c in run.cases if c.strategy == ROUTING and c.case_id == "c3")
    assert bad.error_code == "strategy_exception" and "sk-secret" not in run.model_dump_json()


async def test_held_out_isolation_and_requirements(env):
    env.script_good()
    with pytest.raises(PolicyError) as e:  # held-out không dùng benchmark
        await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.held.id,
                                          policy_version=env.policy.version, baseline_model_id="m"))
    assert e.value.status == 400
    with pytest.raises(PolicyError):  # regression không chạy trên dataset phát triển
        await env.ev.run(ADMIN, env.regression(dataset=env.dev))
    with pytest.raises(PolicyError):  # thiếu tiêu chí đã chốt
        await env.ev.run(ADMIN, RunCreate(kind="regression", dataset_id=env.held.id, policy_version=env.policy.version))
    with pytest.raises(PolicyError) as e:
        await env.ev.run(ENG_A, env.regression())
    assert e.value.status == 403


async def test_regression_verdicts_pass_fail_and_insufficient(env):
    env.script_good()
    passed = await env.ev.run(ADMIN, env.regression())
    assert passed.regression.status == "pass" and passed.valid_until == NOW + timedelta(hours=2)

    env.factory.routing_s.outcomes["c1"] = ok("wrong")
    env.factory.routing_s.outcomes["c2"] = ok("wrong")
    failed = await env.ev.run(ADMIN, env.regression())  # quality 1/3 < 0.8
    assert failed.regression.status == "fail"

    env.script_good()
    env.factory.routing_s.outcomes = {
        k: v.model_copy(update={"latency_ms": None}) for k, v in env.factory.routing_s.outcomes.items()
    }
    missing = await env.ev.run(ADMIN, env.regression())  # không đo được latency (bắt buộc)
    assert missing.regression.status == "insufficient_data" and missing.regression.missing == ["latency"]

    env.script_good()
    env.factory.routing_s.outcomes["c1"] = CaseOutcome(answer="wrong", model_id="m", cost_usd=Decimal("0.01"), safe=True)
    both = await env.ev.run(ADMIN, env.regression())  # vừa fail quality vừa thiếu latency → FAIL
    assert both.regression.status == "fail"


async def test_unsafe_output_fails_gate(env):
    env.script_good()
    env.factory.routing_s.outcomes["c2"] = ok("Paris", safe=False)
    run = await env.ev.run(ADMIN, env.regression())
    assert run.regression.status == "fail"
    assert next(c for c in run.regression.checks if c.metric == "safety").ok is False


async def test_gate_feeds_f03_activation_and_blocks_stale_or_edited_candidates(env):
    env.script_good()
    run = await env.ev.run(ADMIN, env.regression())
    req = ActivateRequest(version=env.policy.version, evaluation_run_id=run.id, confirm=True)
    record = env.activation.activate(ADMIN, env.policy.policy_id, req)  # đường tích hợp thật F05 → F03
    assert record.version == env.policy.version and record.actor_id == "admin_1"

    edited = env.policies.update_policy(ADMIN, env.policy.policy_id, PolicyUpdate(uncertain_difficulty="hard"))
    with pytest.raises(PolicyError) as e:  # báo cáo của ứng viên cũ không dùng cho bản đã sửa
        env.activation.activate(ADMIN, edited.policy_id,
                                ActivateRequest(version=edited.version, evaluation_run_id=run.id, confirm=True))
    assert e.value.details["reason"] == "EVIDENCE_VERSION_MISMATCH"

    run2 = await env.ev.run(ADMIN, env.regression(version=edited.version))
    assert env.ev.get_report(run2.id).config_hash == edited.snapshot.config_hash
    env.activation.activate(ADMIN, edited.policy_id,
                            ActivateRequest(version=edited.version, evaluation_run_id=run2.id, confirm=True))


async def test_f03_rejects_benchmark_failed_and_expired_evidence(env):
    env.script_good()
    bench = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                              policy_version=env.policy.version, baseline_model_id="m"))
    with pytest.raises(PolicyError) as e:
        env.activation.activate(ADMIN, env.policy.policy_id,
                                ActivateRequest(version=env.policy.version, evaluation_run_id=bench.id, confirm=True))
    assert e.value.details["reason"] == "EVIDENCE_NOT_REGRESSION"

    env.factory.routing_s.outcomes["c1"] = ok("wrong")
    env.factory.routing_s.outcomes["c2"] = ok("wrong")
    bad = await env.ev.run(ADMIN, env.regression())
    with pytest.raises(PolicyError) as e:
        env.activation.activate(ADMIN, env.policy.policy_id,
                                ActivateRequest(version=env.policy.version, evaluation_run_id=bad.id, confirm=True))
    assert e.value.details["reason"] == "EVIDENCE_FAILED"

    env.script_good()
    good = await env.ev.run(ADMIN, env.regression())
    env.store.clock = lambda: NOW + timedelta(hours=3)  # quá validity_hours=2
    with pytest.raises(PolicyError) as e:
        env.activation.activate(ADMIN, env.policy.policy_id,
                                ActivateRequest(version=env.policy.version, evaluation_run_id=good.id, confirm=True))
    assert e.value.details["reason"] == "EVIDENCE_EXPIRED"


async def test_findings_point_to_cases_for_costly_group(env):
    env.script_good()
    env.factory.routing_s.outcomes["c3"] = ok("QED", model="m_strong", cost="5.0", latency=2000)
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m"))
    finding = next(f for f in run.findings if f.group_type == "task_type" and f.group == "reasoning")
    assert {"high_cost", "slow"} <= set(finding.reasons) and finding.case_ids == ["c3"]


async def test_sharing_limits_engineers_to_granted_apps(env):
    env.script_good()
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m"))
    assert env.ev.list_shared(ENG_A) == []  # chưa chia sẻ
    env.ev.share(ADMIN, run.id, ["app_a"])
    assert [r.id for r in env.ev.list_shared(ENG_A)] == [run.id]
    assert "cases" not in env.ev.get_shared(ENG_A, run.id).model_dump()  # chỉ số tổng hợp
    for actor in (ENG_B,):
        assert env.ev.list_shared(actor) == []
        with pytest.raises(PolicyError) as e:
            env.ev.get_shared(actor, run.id)
        assert e.value.status == 404
    with pytest.raises(PolicyError) as e:
        env.ev.share(ENG_A, run.id, ["app_a"])
    assert e.value.status == 403


async def test_pii_masked_in_stored_previews(env):
    env.script_good()
    env.factory.routing_s.outcomes["c1"] = ok("mail me at a.b@corp.com or call +84 912 345 678, 4111 1111 1111 1111")
    run = await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                            policy_version=env.policy.version, baseline_model_id="m"))
    preview = next(c.answer_preview for c in run.cases if c.strategy == ROUTING and c.case_id == "c1")
    assert "a.b@corp.com" not in preview and "912 345 678" not in preview and "4111" not in preview
    assert mask_pii(None) is None


async def test_quality_source_for_f04_comes_from_latest_benchmark(env):
    assert env.ev.latest_quality_by_model() == {}
    env.script_good()
    await env.ev.run(ADMIN, RunCreate(kind="benchmark", dataset_id=env.dev.id,
                                      policy_version=env.policy.version, baseline_model_id="m"))
    assert env.ev.latest_quality_by_model() == {"m_fast": 1.0, "m_strong": 1.0}


def test_dataset_versions_are_unique_and_hashed(env):
    with pytest.raises(PolicyError):
        env.ev.create_dataset(ADMIN, DatasetCreate(name="dev", version="1", cases=CASES))
    other = env.ev.create_dataset(ADMIN, DatasetCreate(name="dev", version="2", cases=CASES[:1]))
    assert other.content_hash != env.dev.content_hash
    with pytest.raises(PolicyError):
        env.ev.register_criteria(ADMIN, CriteriaCreate(version="c1", max_total_cost_usd=Decimal(1), max_avg_latency_ms=1))
