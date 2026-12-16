from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from src.core.config import Settings
from src.gateway.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.gateway.adapters.litellm_provider import GROQ_ENDPOINT, OPENAI_ENDPOINT
from src.main import app
from src.models.observability import RequestTrace
from src.models.policy import Model, ModelSnapshot, PolicySnapshot, PolicyVersion, Provider, SnapshotPrice
from src.models.policy_optimization import Preference
from src.models.routing import ModelCandidate
from src.models.routing import PolicySnapshot as RoutingPlan
from src.models.smart_routing import SmartRoutingObjective
from src.observability.api import ObservabilitySources
from src.observability.service import InMemoryTraceStore, VersionedPricing
from src.policy.catalog import catalog_revision
from tests.test_api.test_admin_policy import auth_headers, services  # noqa: F401

NOW = datetime(2026, 12, 2, tzinfo=UTC)
ROUTE = "/api/v1/admin/applications/{}/policy-recommendations"


@pytest.fixture
def trace():
    def create(request_id, *, app_id, model="strong", version="policy_v20", success=False, explicit=False):
        return RequestTrace.model_validate({
            "id": request_id, "application_id": app_id, "created_at": NOW - timedelta(hours=1),
            "status": "success" if success else "error", "error_code": None if success else "NO_ROUTE",
            "classification": {"task_type": "helpdesk", "difficulty": "medium" if success else "hard", "confidence": .9},
            "routing": {
                "selected_model": model, "actual_model": model if success else None, "policy_version": version,
                "difficulty_source": "explicit" if explicit else None,
            },
            "attempts": [{
                "model_id": model, "attempt_number": 1, "dispatched_at": NOW - timedelta(hours=1),
                "status": "success" if success else "timeout", "error_code": None if success else "ATTEMPT_TIMEOUT",
            }],
            "latency_ms": 16000,
        })

    return create


@pytest.fixture
def catalog():
    providers = {
        "openai": Provider(
            id="openai", name="OpenAI", base_url=OPENAI_ENDPOINT, secret_ref="OPENAI_API_KEY",
            kind="external", status="active", created_at=NOW, verified_at=NOW,
        ),
        "groq": Provider(
            id="groq", name="Groq", base_url=GROQ_ENDPOINT, secret_ref="GROQ_API_KEY",
            kind="external", status="active", created_at=NOW, verified_at=NOW,
        ),
    }
    rows = []
    for model_id, name, provider_id, output_limit, price_in, price_out in (
        ("strong", "gpt-5.4", "openai", 1536, "2.50", "15.00"),
        ("mini", "gpt-5.4-mini", "openai", 1536, "0.75", "4.50"),
        ("oss", "openai/gpt-oss-120b", "groq", 1024, "0.15", "0.60"),
    ):
        price = SnapshotPrice(price_in=price_in, price_out=price_out, effective_from=NOW - timedelta(days=2))
        model = Model(
            id=model_id, provider_id=provider_id, model_name=name, enabled=True, context_limit=None,
            capabilities={"max_output_tokens": output_limit}, prices=[price], created_at=NOW, verified_at=NOW,
        )
        provider = providers[provider_id]
        snapshot = ModelSnapshot(
            id=model_id, provider_id=provider_id, provider_kind=provider.kind, model_name=name,
            price_in=price.price_in, price_out=price.price_out, context_limit=None, prices=(price,),
            catalog_revision=catalog_revision(provider, model, prices=(price,)),
        )
        rows.append((provider, model, snapshot))
    return rows


@pytest.fixture
def policy(catalog):
    def build(app_id):
        rules = [
            {"difficulty": "easy", "primary_model": "oss"},
            {"difficulty": "medium", "primary_model": "oss"},
            {"difficulty": "hard", "primary_model": "strong", "fallback_models": ["mini"]},
        ]
        snapshot = PolicySnapshot(
            version="policy_v20", scope="application" if app_id else "global", application_id=app_id,
            name="Test policy", rules=rules, constraints={}, uncertain_difficulty="medium",
            on_exhausted="error", global_fallback_models=(), models=tuple(row[2] for row in catalog),
            config_hash="c" * 64,
        )
        return PolicyVersion(policy_id="pol_example", version=snapshot.version, seq=20, created_by="admin",
                             created_at=NOW - timedelta(days=2), snapshot=snapshot)
    return build


@pytest.fixture
def plan():
    return RoutingPlan(
        version="policy_v20", app_id="app_example", uncertain_difficulty="medium",
        max_latency_ms=40000, max_cost_units=30000000, classifier_cost_units=746400, models=(
            ModelCandidate("strong", "openai", True, 15000, 23947500),
            ModelCandidate("mini", "openai", True, 15000, 7184250),
            ModelCandidate("oss", "groq", True, 15000, 668850),
        ), routes={"easy": ("oss",), "medium": ("oss",), "hard": ("strong", "mini")},
    )


@pytest.mark.parametrize("history_has_oss", [True, False])
def test_agent_requires_measured_candidate_and_replays_budget(policy, plan, trace, history_has_oss):
    from src.evaluation.advisor.recommendations import recommend_fallback

    app_id = "app_example"
    history = [trace("req_timeout", app_id=app_id)]
    history.append(trace("req_success", app_id=app_id if history_has_oss else "app_other", model="oss", success=True))
    recommendation = recommend_fallback(policy(app_id), plan, history, {"oss"})
    if not history_has_oss:
        assert recommendation is None
        return
    assert recommendation.fallback_after == ("oss",)
    assert recommendation.remaining_budget_usd == Decimal("0.0053061")
    assert recommendation.timeout_trace_ids == ("req_timeout",)


@pytest.mark.parametrize("other_trace", ["explicit", "old_version", "wrong_app"])
def test_agent_filters_nonmatching_timeout_traces(policy, plan, trace, other_trace):
    from src.evaluation.advisor.recommendations import recommend_fallback

    app_id = "app_example"
    assert recommend_fallback(policy(app_id), plan, [
        trace("req_timeout", app_id="app_other" if other_trace == "wrong_app" else app_id,
              version="policy_v19" if other_trace == "old_version" else "policy_v20",
              explicit=other_trace == "explicit"),
        trace("req_success", app_id=app_id, model="oss", success=True),
    ], {"oss"}) is None


@pytest.mark.parametrize(("objective", "strategy", "signal"), [
    ("reliability", "latency_optimized", "reliability"),
    ("latency", "balanced", "latency"),
    ("cost", "balanced", "cost"),
    ("reliability", "balanced", "fallback"),
])
def test_smart_recommendation_uses_measured_jev_requests(policy, plan, trace, objective, strategy, signal):
    from src.evaluation.advisor.recommendations import recommend_smart_routing

    record = policy(plan.app_id)
    record = record.model_copy(update={"snapshot": record.snapshot.model_copy(update={
        "rules": [], "smart_routing": SmartRoutingObjective(strategy=strategy, allowed_model_ids=("strong", "oss")),
        "constraints": record.snapshot.constraints.model_copy(update={"max_input_tokens": 4096}),
    })})
    history = [
        trace("req_timeout", app_id=plan.app_id).model_copy(update={"classification": None}),
        trace("req_slow", app_id=plan.app_id, success=True).model_copy(update={
            "classification": None, "latency_ms": 5000, "estimated_cost_usd": Decimal("0.003"),
        }),
        trace("req_fast", app_id=plan.app_id, model="oss", success=True).model_copy(update={
            "classification": None, "latency_ms": 700, "estimated_cost_usd": Decimal("0.0005"),
        }),
    ]
    pref = Preference(objective=objective, p95_ms=1000 if objective == "latency" else None,
                      cost_limit_usd="0.002" if objective == "cost" else None)
    result = recommend_smart_routing(record, plan, history, {"strong", "oss"}, pref)
    assert result.signal == signal
    assert result.max_input_tokens == 4096
    assert "req_fast" in result.trace_ids
    if signal == "latency":
        assert result.candidate_p95_ms == 700
        assert result.smart_routing.normalized_weights() == (0.30, 0.15, 0.55)
    if signal == "cost":
        assert result.smart_routing.max_estimated_cost_usd == result.max_cost_per_request_usd == Decimal("0.002")
    if signal == "fallback":
        assert result.smart_routing.explicit_fallback_models == ("oss",)


@pytest.fixture
def runtime(monkeypatch, catalog, services):  # noqa: F811
    traces = InMemoryTraceStore(clock=lambda: NOW)
    monkeypatch.setattr(app.state, "observability_sources",
                        ObservabilitySources(traces, VersionedPricing(()), lambda _: True), raising=False)
    config = ActiveRoutingSettings(
        max_cost_usd="0.03", max_input_tokens=2048, max_output_tokens=1536, attempt_timeout_ms=15000,
        request_timeout_ms=40000, classifier_prompt_version="v2",
    )
    gateway = ActivePolicyGateway(Settings(_env_file=None), config, traces)
    monkeypatch.setattr(gateway, "_app_allows_egress", lambda _app_id: True)
    monkeypatch.setattr(gateway, "_read_catalog", lambda _ids: [(provider, model) for provider, model, _ in catalog])
    monkeypatch.setattr("src.gateway.active_gateway.resolve_provider_key", lambda *_: "fixture")
    for provider, model, _ in catalog:
        services.store.providers[provider.id] = provider
        services.store.models[model.id] = model
    monkeypatch.setattr(app.state, "gateway", gateway, raising=False)
    return traces


async def test_endpoint_has_admin_only_access(client, services, auth_headers, runtime):  # noqa: F811
    admin, engineer, _ = auth_headers
    path = ROUTE.format("app_missing")
    assert (await client.get(path)).status_code == 401
    assert (await client.get(path, headers=engineer)).status_code == 403
    assert (await client.get(path, headers=admin)).status_code == 404


async def test_endpoint_ignores_global_policy_and_validates_window(
    client, services, auth_headers, runtime, policy,  # noqa: F811
):
    admin, _, _ = auth_headers
    app_id = (await client.get("/api/v1/applications", headers=admin)).json()[0]["id"]
    record = policy(None)
    services.store.versions[record.version] = record
    services.store.set_active(None, record.version)
    result = await client.get(ROUTE.format(app_id), headers=admin)
    assert result.status_code == 200
    assert result.json()["status"] == "no_app_policy"
    assert result.json()["proposal"] is None
    assert (await client.get(ROUTE.format(app_id), params={"days": 31}, headers=admin)).status_code == 422


async def test_endpoint_exposes_diff_without_writing_policy(
    client, services, auth_headers, runtime, policy, trace,  # noqa: F811
):
    admin, _, _ = auth_headers
    app_id = (await client.get("/api/v1/applications", headers=admin)).json()[0]["id"]
    record = policy(app_id)
    services.store.clock = lambda: NOW
    services.store.versions[record.version] = record
    services.store.set_active(app_id, record.version)
    runtime.save(trace("req_fail", app_id=app_id))
    runtime.save(trace("req_ok", app_id=app_id, model="oss", success=True))
    runtime.save(trace("req_other", app_id="app_other"))

    response = await client.get(ROUTE.format(app_id), headers=admin)

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["status"] == "proposed"
    assert body["scanned_traces"] == 2
    assert body["policy_version"] == "policy_v20"
    assert body["proposal"]["fallback_after"] == ["oss"]
    assert "req_other" not in response.text
    assert services.store.active_for(app_id) == record.version
    assert tuple(services.store.versions) == (record.version,)
    assert services.store.audit == []


async def test_jev_endpoint_returns_only_eligible_app_evidence_without_writes(
    client, services, auth_headers, runtime, policy, trace,  # noqa: F811
):
    admin, _, _ = auth_headers
    app_id = (await client.get("/api/v1/applications", headers=admin)).json()[0]["id"]
    record = policy(app_id)
    record = record.model_copy(update={"snapshot": record.snapshot.model_copy(update={
        "rules": (), "smart_routing": SmartRoutingObjective(allowed_model_ids=("strong", "oss")),
    })})
    services.store.clock = lambda: NOW
    services.store.versions[record.version] = record
    services.store.set_active(app_id, record.version)
    runtime.save(trace("req_fail", app_id=app_id).model_copy(update={"classification": None}))
    runtime.save(trace("req_explicit", app_id=app_id, model="oss", success=True, explicit=True))
    runtime.save(trace("req_outside", app_id="app_other", model="oss", success=True))
    empty = (await client.get(ROUTE.format(app_id), headers=admin)).json()
    assert empty["status"] == "no_supported_signal" and empty["smart_routing_proposal"] is None
    runtime.save(trace("req_win", app_id=app_id, model="oss", success=True).model_copy(update={"classification": None}))

    response = await client.get(ROUTE.format(app_id), headers=admin)
    assert response.status_code == 200
    data = response.json()
    smart = data["smart_routing_proposal"]
    assert data["status"] == "proposed" and data["proposal"] is None
    assert smart["signal"] == "fallback"
    assert smart["smart_routing"]["explicit_fallback_models"] == ["oss"]
    assert smart["trace_ids"] == ["req_fail", "req_win"]
    assert tuple(services.store.versions) == (record.version,) and services.store.audit == []
