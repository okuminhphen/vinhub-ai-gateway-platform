"""Test bindings for the active Gateway with a synthetic, priced model."""

from types import SimpleNamespace

import pytest

from src.config import Settings
from src.models.policy import Actor, ModelCreate, PolicyConstraints, PolicyDraft, ProviderCreate
from src.models.routing import DIFFICULTIES
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.catalog import CatalogService
from src.services.observability import InMemoryTraceStore
from src.services.policy import PolicyService
from src.services.policy_store import PolicyStore
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier


@pytest.fixture(name="input_limit_runtime")
def make_input_limit_runtime(monkeypatch):
    actor = Actor(id="admin_limits", role="platform_admin")
    store = PolicyStore()
    catalog = CatalogService.for_store(store, SuccessfulCatalogVerifier())
    policies = PolicyService(store, catalog)
    provider = catalog.create_provider(
        actor, ProviderCreate(name="OpenAI limits fixture", base_url="https://api.openai.com/v1",
                              secret_ref="OPENAI_API_KEY"),
    )
    model = catalog.create_model(
        actor,
        ModelCreate(provider_id=provider.id, model_name="gpt-5-mini", context_limit=131072,
                    capabilities={"chat": True, "max_output_tokens": 256},
                    price={"price_in": "2.50", "price_out": "2.00"}),
    )
    records = {}

    def save_policy(app_id, *, limit=None, cost=None, smart_routing=None):
        record = policies.create_policy(actor, PolicyDraft(
            name="Input limit fixture", application_id=app_id,
            rules=[{"difficulty": difficulty, "primary_model": model.id} for difficulty in DIFFICULTIES],
            constraints=PolicyConstraints(max_input_tokens=limit, max_cost_per_request_usd=cost),
            smart_routing=smart_routing,
        ))
        records[app_id] = record
        return record

    def gateway(config=None, *, classifier=None, smart_router=None):
        settings = Settings(_env_file=None, openai_api_key="synthetic-input-limit")
        active = ActivePolicyGateway(
            settings, config or ActiveRoutingSettings(_env_file=None), InMemoryTraceStore(),
            classifier=classifier, smart_router=smart_router,
        )
        monkeypatch.setattr(active, "_read_snapshot", records.get)
        monkeypatch.setattr(active, "_read_catalog", lambda _: [(provider, model)])
        monkeypatch.setattr(active, "_app_allows_egress", records.__contains__)
        return active

    return SimpleNamespace(gateway=gateway, save_policy=save_policy, model=model, provider=provider)
