"""Explicit loopback harness for the authenticated F02/F04/F05 application."""

import json
from datetime import UTC, datetime

from fastapi import FastAPI

from src.api.admin_policy import PolicyServices, get_catalog_writer, get_policy_services
from src.api.deps import get_store
from src.api.evaluations import EvaluationSources
from src.api.observability import ObservabilitySources
from src.config import get_settings
from src.models.observability import TokenUsage, TraceNames
from src.models.policy import (
    Actor,
    ModelCreate,
    PolicyConstraints,
    PolicyDraft,
    PolicyUpdate,
    PolicyVersion,
    PriceInput,
    ProviderCreate,
)
from src.models.routing import ModelCandidate, PolicySnapshot, ProviderCompletion
from src.services.activation import GateEvidenceProvider, UnconfiguredGateProvider
from src.services.applications import seed_store
from src.services.gateway import Gateway
from src.services.observability import AlertMonitor, InMemoryTraceStore, VersionedPricing
from src.services.policy_store import PolicyStore
from src.services.prompt_routing import ProviderTimeoutError
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier
from tests.fixtures.f05.f03_gate import FixtureF03Gate
from tests.fixtures.f05.runtime import FixtureClock, build_runtime


class DemoProvider:
    """Synthetic provider at the egress boundary of the real F01 router."""

    def __init__(self, *, capture: bool):
        self.capture = capture
        self.calls = []

    async def invoke(self, model_id: str, payload: str) -> ProviderCompletion:
        body = json.loads(payload)
        messages = body["messages"]
        if self.capture:
            self.calls.append((model_id, messages, body["temperature"]))
        if model_id == "model_strong" and any("[fallback]" in message["content"] for message in messages):
            raise ProviderTimeoutError
        return ProviderCompletion(
            "[MOCK] Phản hồi mẫu từ provider giả lập.",
            usage=TokenUsage(prompt_tokens=12, completion_tokens=8, total_tokens=20),
        )


class DemoPolicies:
    def __init__(self, services: PolicyServices):
        self.services = services

    def get(self, app_id: str) -> PolicySnapshot | None:
        with self.services.store.lock:
            active = self.services.activation.get_active_snapshot()
            if active is None:
                return None
            available = frozenset(self.services.catalog.routing_candidates())
        return PolicySnapshot(
            version=active.version,
            app_id=app_id,
            models=tuple(
                ModelCandidate(model.id, model.provider_id, True, 100, _DEMO_COSTS[model.id]) for model in active.models
            ),
            routes={
                rule.difficulty: (rule.primary_model, *rule.fallback_models)
                for rule in active.rules
                if rule.task_type == "default"
            },
            uncertain_difficulty=active.uncertain_difficulty,
            max_latency_ms=active.constraints.max_latency_ms or 1000,
            max_cost_units=5,
            blocked_models=frozenset(model.id for model in active.models if model.id not in available),
        )


_DEMO_COSTS = {"model_economy": 1, "model_balanced": 2, "model_strong": 3}


def build_demo_policy(
    actor: Actor, gate: GateEvidenceProvider | None = None
) -> tuple[PolicyServices, PolicyVersion]:
    services = PolicyServices(
        store=PolicyStore(clock=FixtureClock()),
        gate=gate if gate is not None else UnconfiguredGateProvider(),
        verifier=SuccessfulCatalogVerifier(),
    )
    providers = [
        services.catalog.create_provider(
            actor,
            ProviderCreate(
                name=name,
                base_url=f"https://{name}.invalid",
                secret_ref="DEMO_PROVIDER",
            ),
        )
        for name in ("demo-alpha", "demo-beta")
    ]
    for desired_id, index in (("model_economy", 0), ("model_balanced", 1), ("model_strong", 0)):
        model = services.catalog.create_model(
            actor,
            ModelCreate(
                model_name=desired_id,
                provider_id=providers[index].id,
                price=PriceInput(price_in="8", price_out="12"),
            ),
        )
        services.store.models[desired_id] = services.store.models.pop(model.id).model_copy(update={"id": desired_id})
    initial = services.policies.create_policy(
        actor,
        PolicyDraft.model_validate(
            {
                "name": "G1 synthetic pilot",
                "uncertain_difficulty": "hard",
                "constraints": PolicyConstraints(max_latency_ms=1000),
                "rules": [
                    {"difficulty": difficulty, "primary_model": primary, "fallback_models": [fallback]}
                    for difficulty, primary, fallback in (
                        ("easy", "model_economy", "model_balanced"),
                        ("medium", "model_balanced", "model_economy"),
                        ("hard", "model_strong", "model_balanced"),
                    )
                ],
            }
        ),
    )
    # The local fixture starts with an already-active policy.
    services.store.active_version = initial.version
    candidate = services.policies.update_policy(actor, initial.policy_id, PolicyUpdate(uncertain_difficulty="medium"))
    return services, candidate


def configure_demo(app: FastAPI, *, scenario: str = "pass", capture: bool = False) -> DemoProvider:
    if get_settings().app_env == "production":
        raise RuntimeError("The G1 demo requires a non-production environment")

    apps = seed_store()
    admin = apps.find_user_by_email("admin@example.test")
    actor = Actor(id=admin.id, role="platform_admin")
    gate = FixtureF03Gate()
    services, candidate = build_demo_policy(actor, gate)
    runtime = build_runtime(
        scenario=scenario,
        app_ids=tuple(apps.apps),
        policy_binding=(candidate.policy_id, candidate.version, candidate.snapshot.config_hash),
    )
    gate.add_source(runtime, candidate)
    trace_store = InMemoryTraceStore()
    pricing = VersionedPricing(runtime.runner.prices)
    alerts = AlertMonitor(trace_store, pricing, lambda: datetime.now(UTC))
    provider = DemoProvider(capture=capture)
    app.state.gateway = Gateway(
        DemoPolicies(services),
        dict.fromkeys(services.store.providers, provider),
        trace_store,
        pricing,
    )
    app.dependency_overrides[get_store] = lambda: apps
    app.dependency_overrides[get_policy_services] = lambda: services
    app.dependency_overrides[get_catalog_writer] = lambda: services.catalog

    demo_model_names = {
        "model_economy": "Economy Model",
        "model_balanced": "Balanced Model",
        "model_strong": "Strong Model",
    }

    def trace_names(application_ids: set[str], model_ids: set[str]) -> TraceNames:
        return TraceNames(
            applications={app_id: apps.apps[app_id].name for app_id in application_ids if app_id in apps.apps},
            models={model_id: demo_model_names[model_id] for model_id in model_ids & demo_model_names.keys()},
        )

    app.state.observability_sources = ObservabilitySources(
        trace_store, pricing, apps.apps.__contains__, alerts=alerts, trace_names=trace_names,
    )
    app.state.evaluation_sources = EvaluationSources(runtime.datasets, runtime.runner, auto_work=True)
    return provider


if __name__ == "__main__":
    from argparse import ArgumentParser

    import uvicorn

    from src.main import app

    parser = ArgumentParser(description="Run the G1 integration demo on loopback")
    parser.add_argument("--scenario", choices=("pass", "fail", "insufficient_data"), default="pass")
    configure_demo(app, scenario=parser.parse_args().scenario)
    uvicorn.run(app, host="127.0.0.1", port=8017)
