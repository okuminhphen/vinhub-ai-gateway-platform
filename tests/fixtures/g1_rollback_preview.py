"""Loopback-only PostgreSQL fixture for the G1 activation and rollback acceptance."""

import json
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict

from src.applications import api as f02_routes
from src.applications.adapters.postgres_store import PostgresApplicationStore
from src.core.config import get_settings
from src.core.db import migrate, open_postgres
from src.core.errors import install_error_handlers
from src.evaluation import api as evaluations
from src.evaluation.adapters.postgres_regression import PostgresRegressionStore
from src.evaluation.gate import RegressionApproval
from src.gateway import api as gateway
from src.gateway.rate_limit import SlidingWindowRateLimiter
from src.gateway.service import Gateway
from src.models.policy import Actor, ModelCreate, PolicyDraft, PolicyUpdate, PriceInput, ProviderCreate, RoutingRule
from src.models.routing import ModelCandidate, PolicySnapshot
from src.observability import api as observability
from src.observability.adapters.postgres_store import PostgresTraceStore, PostgresVersionedPricing
from src.policy import api as admin_policy
from src.policy.adapters.postgres_store import policy_transaction, read_active_snapshot
from src.policy.catalog import CatalogService
from src.policy.service import PolicyService
from src.policy.store import PolicyError
from tests.fixtures.f03_catalog import SuccessfulCatalogVerifier
from tests.fixtures.f05.f03_gate import server_binding
from tests.fixtures.f05.runtime import build_runtime, regression_request
from tests.fixtures.g1_integration_preview import DemoProvider

ADMIN_EMAIL = "admin.rollback@example.test"
ENGINEER_IN_EMAIL = "engineer.in.rollback@example.test"
ENGINEER_OUT_EMAIL = "engineer.out.rollback@example.test"
DEMO_PASSWORD = "synthetic-test-pass"
RUNTIME_FINGERPRINT = sha256(b"g1-rollback-loopback-fixture-v1").hexdigest()
CLIENT_ORIGIN = "http://127.0.0.1:3153"


@dataclass(frozen=True)
class PreviewSample:
    app_id: str
    policy_id: str
    version_a: str
    version_b: str
    pass_a: str
    pass_b: str
    fail_a: str
    expired_a: str
    missing: str = "eval_fixture_missing"


def require_acceptance_database(url: str, *, test_schema: bool = False) -> tuple[str, str]:
    """Fail before connecting unless the DSN explicitly selects the isolated target."""
    try:
        params = conninfo_to_dict(url)
    except ProgrammingError:
        raise RuntimeError("Use the loopback p135_acceptance database") from None
    allowed = {"user", "password", "host", "port", "dbname"}
    expected_database, schema = "p135_acceptance", "public"
    if test_schema:
        allowed.add("options")
        expected_database = "p135_test"
        option = params.get("options", "")
        schema = option.removeprefix("-csearch_path=")
        suffix = schema.removeprefix("g1_test_")
        if option != f"-csearch_path={schema}" or schema == suffix or len(suffix) != 32 or not all(
            char in "0123456789abcdef" for char in suffix
        ):
            raise RuntimeError("The acceptance test requires its isolated pytest schema")
    if (params.keys() - allowed or params.get("host") not in {"127.0.0.1", "::1"}
            or params.get("dbname") != expected_database or not params.get("port")
            # libpq can apply a host address, service or session overrides independently of the URL.
            or any(os.getenv(name) for name in ("PGHOSTADDR", "PGSERVICE", "PGOPTIONS"))):
        raise RuntimeError("Use the loopback p135_acceptance database")
    return expected_database, schema


class FixturePolicySource:
    """Look up the current F03 snapshot from the same isolated PostgreSQL DB."""

    def __init__(self, url: str):
        self.url = url

    def get(self, app_id: str) -> PolicySnapshot | None:
        version = read_active_snapshot(self.url, app_id)
        if version is None:
            return None
        snapshot = version.snapshot
        return PolicySnapshot(
            version=version.version,
            app_id=app_id,
            models=tuple(ModelCandidate(model.id, model.provider_id, False, 100, 1) for model in snapshot.models),
            routes={
                rule.difficulty: (rule.primary_model, *rule.fallback_models)
                for rule in snapshot.rules if rule.task_type == "default"
            },
            uncertain_difficulty=snapshot.uncertain_difficulty,
            max_latency_ms=snapshot.constraints.max_latency_ms or 1000,
            max_cost_units=5,
            fallback_on=frozenset(snapshot.fallback_on),
        )


def _seed_policy(url, actor, app_id, suffix):
    with policy_transaction(url, write=True) as store:
        catalog = CatalogService.for_store(store, SuccessfulCatalogVerifier())
        provider = catalog.create_provider(actor, ProviderCreate(
            name=f"fixture-rollback-{suffix}", base_url="https://g1-rollback.invalid", secret_ref="DEMO_PROVIDER",
        ))
        alpha, beta = [
            catalog.create_model(actor, ModelCreate(
                model_name=name, provider_id=provider.id, price=PriceInput(price_in="8", price_out="12"),
            ))
            for name in ("Fixture Alpha", "Fixture Beta")
        ]

    # Reload assigned PostgreSQL price IDs before capturing catalog revisions.
    with policy_transaction(url, write=True) as store:
        policies = PolicyService(store, CatalogService.for_store(store))

        def rules(main, fallback):
            return [
                RoutingRule(difficulty=level, primary_model=main.id, fallback_models=[fallback.id])
                for level in ("easy", "medium", "hard")
            ]

        a = policies.create_policy(actor, PolicyDraft(
            name=f"G1 Rollback fixture {suffix}", application_id=app_id, rules=rules(alpha, beta),
        ))
        b = policies.update_policy(actor, a.policy_id, PolicyUpdate(rules=rules(beta, alpha)))
    return a, b, provider


def _seed_report(store, actor, version, now, *, scenario="pass", expired=False):
    runtime = build_runtime(
        scenario=scenario,
        app_ids=(version.snapshot.application_id,),
        policy_binding=(version.policy_id, version.version, version.snapshot.config_hash),
        routing_fingerprint=RUNTIME_FINGERPRINT,
    )
    runtime.clock.value = now - timedelta(hours=2) if expired else now - timedelta(minutes=2)
    # The real dashboard requires the live report shape for confirmation. Only this
    # isolated harness wraps synthetic measurements in that shape.
    runtime.runner.execution_mode = "live"
    runtime.runner.profile = "live_f01_v1"
    for outcome in runtime.executor.outcomes.values():
        outcome["latency_source"] = "gateway"
    request = regression_request(
        policy_id=version.policy_id, policy_version=version.version, execution_profile=runtime.runner.profile,
    )
    approval = RegressionApproval(request, server_binding(runtime), version.snapshot.config_hash)
    runtime.runner.regression_approval = approval
    run = runtime.runner.submit(request, actor_id=actor.id)
    if not runtime.runner.work(run.run_id):
        raise RuntimeError("F05 preview run could not complete")
    completed, evidence = runtime.repository.gate_record(run.run_id)
    if evidence.regression.status != scenario:
        raise RuntimeError("Unexpected F05 preview outcome")
    store.approve(approval)
    store.save(completed, evidence, runtime.repository.results(run.run_id))
    return run.run_id


def build_preview(*, test_schema: bool = False) -> tuple[FastAPI, PreviewSample]:
    if os.getenv("APP_ENV", "").strip().casefold() == "production" or get_settings().app_env == "production":
        raise RuntimeError("The G1 rollback preview requires a non-production environment")
    settings = get_settings()
    if test_schema and settings.app_env != "test":
        raise RuntimeError("The pytest schema requires APP_ENV=test")
    url = settings.database_url
    expected_db, expected_schema = require_acceptance_database(url, test_schema=test_schema)
    with open_postgres(url) as connection:
        target = connection.execute("SELECT current_database() AS db, current_schema() AS schema").fetchone()
        if (target["db"], target["schema"]) != (expected_db, expected_schema):
            raise RuntimeError("Unexpected PostgreSQL target for G1 rollback preview")
    migrate(url)

    suffix = uuid4().hex[:8]
    apps = PostgresApplicationStore(url)
    admin = apps.upsert_user(ADMIN_EMAIL, DEMO_PASSWORD, "platform_admin")
    engineer = apps.upsert_user(ENGINEER_IN_EMAIL, DEMO_PASSWORD, "ai_engineer")
    apps.upsert_user(ENGINEER_OUT_EMAIL, DEMO_PASSWORD, "ai_engineer")
    app_id = apps.create_app(engineer, f"G1 Rollback fixture {suffix}", "Dữ liệu tổng hợp").id
    actor = Actor(id=admin.id, role=admin.role)
    a, b, provider = _seed_policy(url, actor, app_id, suffix)
    now = datetime.now(UTC)
    with open_postgres(url) as connection:
        store = PostgresRegressionStore(connection)
        sample = PreviewSample(
            app_id=app_id, policy_id=a.policy_id, version_a=a.version, version_b=b.version,
            pass_a=_seed_report(store, actor, a, now), pass_b=_seed_report(store, actor, b, now),
            fail_a=_seed_report(store, actor, a, now, scenario="fail"),
            expired_a=_seed_report(store, actor, a, now, expired=True),
        )

    traces = PostgresTraceStore(url)
    prices = PostgresVersionedPricing(url)
    app = FastAPI(title="G1 Rollback fixture")
    install_error_handlers(app)
    app.add_exception_handler(PolicyError, admin_policy.policy_error_handler)
    app.add_middleware(CORSMiddleware, allow_origins=[CLIENT_ORIGIN], allow_methods=["*"], allow_headers=["*"],
                       expose_headers=["x-request-id"])
    for router in (f02_routes.router, admin_policy.router, evaluations.router, observability.router):
        app.include_router(router, prefix="/api/v1")
    app.include_router(gateway.router)
    app.state.application_store = apps
    app.state.gateway = Gateway(FixturePolicySource(url), {provider.id: DemoProvider(capture=False)}, traces, prices)
    app.state.gateway_rate_limiter = SlidingWindowRateLimiter(limit=60)
    app.state.observability_sources = observability.ObservabilitySources(
        traces, prices, lambda app_id: apps.get_app(app_id) is not None, provider_lookup=traces.providers_for_models,
    )
    app.dependency_overrides[admin_policy.get_catalog_verifier] = lambda: SuccessfulCatalogVerifier()
    app.dependency_overrides[admin_policy.get_runtime_fingerprint] = lambda: RUNTIME_FINGERPRINT
    return app, sample


if __name__ == "__main__":
    import uvicorn

    os.environ["AUTH_SECRET"] = token_urlsafe(32)
    os.environ["DATABASE_URL"] = os.environ["P135_ACCEPTANCE_DATABASE_URL"]
    app, sample = build_preview()
    print(json.dumps(asdict(sample)), flush=True)
    uvicorn.run(app, host="127.0.0.1", port=8018)
