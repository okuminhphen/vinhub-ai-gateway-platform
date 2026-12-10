"""API F03 — provider, model, routing policy (Contracts §3.3)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from functools import lru_cache
from os import getenv
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from src.api.deps import get_current_user, get_readable_app_ids, get_store
from src.api.errors import error_response
from src.api.evaluations import EvaluationSources
from src.config import get_settings
from src.db import is_postgres
from src.models.f02 import User
from src.models.observability import Identifier
from src.models.policy import (
    ActivateRequest,
    ActivationRecord,
    Actor,
    AuditLog,
    Model,
    ModelCreate,
    ModelPublic,
    ModelUpdate,
    PolicyDraft,
    PolicyUpdate,
    PolicyVersion,
    Provider,
    ProviderCreate,
    ProviderUpdate,
    SharedPolicyDeployment,
    SharedPolicyDeployRequest,
    ValidationResult,
)
from src.models.policy_optimization import Preference
from src.services.activation import ActivationService, GateEvidenceProvider, UnconfiguredGateProvider, policy_status
from src.services.active_gateway import ActivePolicyGateway, ActiveRoutingSettings
from src.services.applications import ApplicationStore
from src.services.catalog import CatalogService
from src.services.catalog_verification import CatalogVerifier
from src.services.evaluation_gate import GateRecordSource, GateResolver
from src.services.f03_evidence import F05GateProvider
from src.services.guardrail import GuardrailPolicyService
from src.services.observability import TraceQuery
from src.services.policy import PolicyService
from src.services.policy_recommendations import PolicyRecommendations, recommend_fallback, recommend_smart_routing
from src.services.policy_store import PolicyError, PolicyStore, not_found, require_admin
from src.services.postgres_policy_optimization import OptimizationStore
from src.services.postgres_policy_store import PostgresPolicyStore, policy_transaction
from src.services.postgres_regression import PostgresRegressionStore
from src.services.response_cache import STORE_ERRORS
from src.services.runtime_drift import check_active_policies, check_scope, log_runtime_checks
from src.services.smart_routing.irt_router import IrtRouter, IrtRouterError
from src.services.smart_routing.metadata_resolver import ModelMetadataResolver
from src.services.smart_routing.model_registry import DynamicModelRegistry


@dataclass
class PolicyServices:
    store: PolicyStore = field(default_factory=PolicyStore)
    gate: GateEvidenceProvider = field(default_factory=UnconfiguredGateProvider)
    verifier: CatalogVerifier = field(default_factory=CatalogVerifier)

    def __post_init__(self) -> None:
        self.catalog = CatalogService.for_store(self.store, self.verifier)
        self.policies = PolicyService(self.store, self.catalog)
        self.guardrails = GuardrailPolicyService(self.store)
        criteria_approver = None
        if isinstance(self.store, PostgresPolicyStore) and getenv("F03_REQUIRE_SECOND_APPROVER", "").lower() == "true":
            criteria_approver = self.store.criteria_approver
        self.activation = ActivationService(self.store, self.policies, self.gate, criteria_approver=criteria_approver)


@lru_cache
def _memory_policy_store() -> PolicyStore:
    return PolicyStore()


GateFactory = Callable[[PostgresPolicyStore], GateEvidenceProvider]


def _database_policy_gate(store: PostgresPolicyStore, routing_fingerprint: str | None) -> GateEvidenceProvider:
    records = PostgresRegressionStore(store.conn, lock_reads=True)
    if not records.configured():
        return UnconfiguredGateProvider()
    resolver = GateResolver(records, routing_fingerprint=routing_fingerprint)
    return F05GateProvider(resolver, records.approval_for)


def get_runtime_fingerprint(request: Request) -> str | None:
    """Fingerprint của Gateway active đang chạy; None khi backend không dùng chế độ này."""
    gateway = getattr(request.app.state, "gateway", None)
    return gateway.routing_fingerprint if isinstance(gateway, ActivePolicyGateway) else None


FingerprintDep = Annotated[str | None, Depends(get_runtime_fingerprint)]


def get_policy_gate(request: Request, fingerprint: FingerprintDep) -> GateFactory:
    sources: EvaluationSources | None = getattr(request.app.state, "evaluation_sources", None)
    if sources is not None and sources.production_gate is not None:
        return sources.production_gate
    return lambda store: _database_policy_gate(store, fingerprint)


def get_catalog_verifier() -> CatalogVerifier:
    return CatalogVerifier()


def get_catalog_writer(
    verifier: Annotated[CatalogVerifier, Depends(get_catalog_verifier)],
) -> CatalogService:
    url = get_settings().database_url
    if is_postgres(url):
        return CatalogService(lambda write: policy_transaction(url, write=write), verifier)
    return CatalogService.for_store(_memory_policy_store(), verifier)


def get_policy_services(
    request: Request, gate_factory: Annotated[GateFactory, Depends(get_policy_gate)],
    verifier: Annotated[CatalogVerifier, Depends(get_catalog_verifier)],
) -> Iterator[PolicyServices]:
    url = get_settings().database_url
    if not is_postgres(url):
        yield PolicyServices(store=_memory_policy_store(), verifier=verifier)
        return
    write = (
        request.method in {"POST", "PATCH", "DELETE"}
        and request.scope["route"].name not in {"validate_policy", "test_guardrail_policy"}
    )
    with policy_transaction(url, write=write) as store:
        yield PolicyServices(store=store, gate=gate_factory(store), verifier=verifier)


def current_actor(user: Annotated[User, Depends(get_current_user)]) -> Actor:
    return Actor(id=user.id, role=user.role)

ActorDep = Annotated[Actor, Depends(current_actor)]


def admin_actor(actor: ActorDep) -> Actor:
    require_admin(actor)
    return actor


AdminDep = Annotated[Actor, Depends(admin_actor)]
ServicesDep = Annotated[PolicyServices, Depends(get_policy_services, scope="function")]


def get_regression_records(services: ServicesDep) -> GateRecordSource | None:
    """Bằng chứng F05 trong cùng giao dịch đọc; kho bộ nhớ không có bằng chứng lưu."""
    store = services.store
    return PostgresRegressionStore(store.conn) if isinstance(store, PostgresPolicyStore) else None


RegressionRecordsDep = Annotated[GateRecordSource | None, Depends(get_regression_records, scope="function")]
CatalogWriterDep = Annotated[CatalogService, Depends(get_catalog_writer)]
ReadableAppsDep = Annotated[frozenset[str], Depends(get_readable_app_ids)]

router = APIRouter()


def policy_error_handler(_request: Request, exc: PolicyError) -> JSONResponse:
    return error_response(exc.status, exc.code, exc.message, exc.details)


def _policy_body(v: PolicyVersion, store: PolicyStore, latest: dict | None = None) -> dict:
    s = v.snapshot
    active = (
        v.version if v.version in store.app_active_versions.values() else None
    ) if s.scope == "shared" else store.active_for(s.application_id)
    return {
        "id": v.policy_id,
        "application_id": s.application_id,
        "scope": s.scope,
        "published_at": v.published_at.isoformat() if v.published_at else None,
        "version": v.version,
        "name": s.name,
        "status": policy_status(
            v.version, active,
            any(record.version == v.version for record in store.activations), latest, store.now(),
        ),
        "latest_evaluation_run_id": latest["run_id"] if latest else None,
        "criteria_approved_by": latest["approved_by"] if latest else None,
        "rules": [r.model_dump(mode="json") for r in s.rules],
        "smart_routing": s.smart_routing.model_dump(mode="json") if s.smart_routing else None,
        "constraints": s.constraints.model_dump(mode="json"),
        "response_cache": s.response_cache.model_dump(mode="json"),
        "uncertain_difficulty": s.uncertain_difficulty,
        "on_exhausted": s.on_exhausted,
        "global_fallback_models": list(s.global_fallback_models),
        "fallback_on": list(s.fallback_on),
        "injection_action": s.injection_action,
        "config_hash": s.config_hash,
        "created_by": v.created_by,
        "created_at": v.created_at.isoformat(),
    }


@router.delete("/admin/applications/{app_id}/response-cache", status_code=204)
async def purge_response_cache(
    app_id: str, request: Request, actor: AdminDep, svc: ServicesDep, readable_apps: ReadableAppsDep,
) -> Response:
    if app_id not in readable_apps:
        raise not_found("ứng dụng")
    cache = getattr(getattr(request.app.state, "gateway", None), "response_cache", None)
    if cache is None:
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Kho cache phản hồi không khả dụng.")
    try:
        await cache.purge(app_id)
    except STORE_ERRORS:
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Kho cache phản hồi không khả dụng.") from None
    svc.store.record_audit(actor, "response_cache.purge", "application", app_id)
    return Response(status_code=204)


# ── providers ──
@router.get("/admin/providers")
def list_providers(actor: AdminDep, svc: ServicesDep) -> dict:
    items = svc.catalog.list_providers(actor)
    return {"items": [Provider.model_dump(p, mode="json") for p in items], "next_cursor": None}


@router.post("/admin/providers", status_code=201)
def create_provider(body: ProviderCreate, actor: AdminDep, catalog: CatalogWriterDep) -> Provider:
    return catalog.create_provider(actor, body)


@router.patch("/admin/providers/{provider_id}")
def update_provider(
    provider_id: str, body: ProviderUpdate, actor: AdminDep, catalog: CatalogWriterDep
) -> Provider:
    return catalog.update_provider(actor, provider_id, body)


@router.get("/admin/providers/{provider_id}/available-models")
def list_available_models(
    provider_id: str, actor: AdminDep, catalog: CatalogWriterDep,
) -> dict[str, list[dict[str, str]]]:
    return {"items": [{"id": name} for name in catalog.available_model_ids(actor, provider_id)]}


# ── router IRT ──
@router.get("/admin/router/models")
async def list_router_models(request: Request, actor: AdminDep) -> dict:
    """F01/F03: model router IRT chấm điểm được (tên API) và các provider router được phép chọn.

    Trang Models dùng để báo model nào router chọn được. Router không trả lời thì `available=false`.
    """
    del actor  # chỉ Platform Admin
    smart = getattr(getattr(request.app.state, "gateway", None), "smart_router", None)
    if not isinstance(smart, IrtRouter):
        return {"available": False, "provider_ids": [], "api_models": []}
    provider_ids = sorted(smart.provider_ids)
    try:
        order, api_map = await smart.client.catalog()
    except IrtRouterError:
        return {"available": False, "provider_ids": provider_ids, "api_models": []}
    return {"available": True, "provider_ids": provider_ids, "api_models": [api_map[name] for name in order]}


# ── models ──
@router.get("/admin/models")
def list_models(actor: AdminDep, svc: ServicesDep) -> dict:
    items = svc.catalog.list_models(actor)
    return {"items": [Model.model_dump(m, mode="json") for m in items], "next_cursor": None}


@router.post("/admin/models", status_code=201)
def create_model(body: ModelCreate, actor: AdminDep, catalog: CatalogWriterDep) -> Model:
    return catalog.create_model(actor, body)


@router.patch("/admin/models/{model_id}")
def update_model(model_id: str, body: ModelUpdate, actor: AdminDep, catalog: CatalogWriterDep) -> Model:
    return catalog.update_model(actor, model_id, body)


@router.get("/admin/models/capabilities")
def list_model_capabilities(actor: AdminDep, svc: ServicesDep) -> dict:
    """Return normalized dynamic capability profiles for all registered models (no secrets)."""
    require_admin(actor)
    registry = DynamicModelRegistry(svc.store)
    profiles = registry.list_profiles(include_disabled=True)
    return {"items": [p.model_dump(mode="json") for p in profiles]}


@router.post("/admin/models/{model_id}/refresh-metadata")
async def refresh_model_metadata(
    model_id: str, actor: AdminDep, catalog: CatalogWriterDep, fetch_remote: bool = False,
) -> dict:
    """Explicitly refresh normalized capability metadata for a model (never called per user request)."""
    external_override = None
    if fetch_remote:
        model_name = await run_in_threadpool(catalog.get_model_name, actor, model_id)
        external_override = await ModelMetadataResolver().fetch_openrouter_model(model_name)
    updated, profile = await run_in_threadpool(
        catalog.refresh_model_metadata, actor, model_id, external_override=external_override,
    )
    return {
        "model": updated.model_dump(mode="json"),
        "profile": profile.model_dump(mode="json") if profile else None,
    }


@router.get("/models")
def list_public_models(actor: ActorDep, svc: ServicesDep, readable_apps: ReadableAppsDep) -> dict:
    """Return usable models without provider configuration."""
    items = svc.catalog.list_public_models()
    if actor.role == "ai_engineer":
        allowed = {
            model.id
            for app_id in readable_apps
            if (snapshot := svc.activation.get_active_snapshot(app_id)) is not None
            for model in snapshot.models
        }
        items = [item for item in items if item.id in allowed]
    return {"items": [ModelPublic.model_dump(m, mode="json") for m in items], "next_cursor": None}


# ── policies ──
@router.get("/admin/applications/{application_id}/policy-recommendations")
def app_policy_recommendations(
    application_id: Identifier, request: Request, response: Response, _actor: AdminDep, svc: ServicesDep,
    apps: Annotated[ApplicationStore, Depends(get_store)],
    days: Annotated[int, Query(ge=1, le=30)] = 7,
) -> PolicyRecommendations:
    application = apps.get_app(application_id)
    if application is None or application.status != "active":
        raise not_found("application")
    response.headers["Cache-Control"] = "no-store"
    end = svc.store.now()
    result = PolicyRecommendations(
        application_id=application_id, window_start=end - timedelta(days=days), window_end=end, status="no_app_policy",
    )
    record = svc.activation.get_active_version(application_id)
    if record is None or (record.snapshot.smart_routing is None and record.snapshot.application_id != application_id):
        return result

    gateway = getattr(request.app.state, "gateway", None)
    sources = getattr(request.app.state, "observability_sources", None)
    if not isinstance(gateway, ActivePolicyGateway) or sources is None:
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Policy recommendation data is unavailable")
    plan = gateway.advice_plan(record, application_id, end)
    sample_limit = 1000
    traces = sources.store.snapshot(frozenset({application_id}), TraceQuery(
        start=result.window_start, end=end, recorded_before=end, limit=sample_limit + 1,
    ))
    verified = {
        model.model_id for model in plan.models
        if svc.catalog.model_issue(model.model_id, end, require_verification=True) is None
    }
    proposal = smart_proposal = None
    if record.snapshot.smart_routing is not None:
        preference = (OptimizationStore(svc.store.conn, application_id).preference()
                      if isinstance(svc.store, PostgresPolicyStore) else Preference())
        smart_proposal = recommend_smart_routing(record, plan, traces[:sample_limit], verified, preference)
    else:
        proposal = recommend_fallback(record, plan, traces[:sample_limit], verified)
    return result.model_copy(update={
        "status": "proposed" if (proposal or smart_proposal) else "no_supported_signal",
        "policy_id": record.policy_id,
        "policy_version": record.version,
        "config_hash": record.snapshot.config_hash,
        "scanned_traces": min(len(traces), sample_limit),
        "truncated": len(traces) > sample_limit,
        "proposal": proposal,
        "smart_routing_proposal": smart_proposal,
    })


@router.get("/admin/routing-policies")
def list_policies(
    request: Request, actor: AdminDep, svc: ServicesDep, records: RegressionRecordsDep, fingerprint: FingerprintDep,
) -> dict:
    versions = svc.policies.list_policies(actor)
    latest = svc.store.latest_regression([v.version for v in versions]) if isinstance(svc.store, PostgresPolicyStore) else {}
    items = [_policy_body(v, svc.store, latest.get(v.version)) for v in versions]
    active_versions = []
    for app_id, version in svc.store.app_active_versions.items():
        v_obj = svc.store.versions.get(version)
        if v_obj is None:
            continue
        active_versions.append({
            "application_id": app_id,
            "version": version,
            "policy_id": v_obj.policy_id,
            "name": v_obj.snapshot.name,
            "smart_routing": (
                v_obj.snapshot.smart_routing.model_dump(mode="json")
                if v_obj.snapshot.smart_routing
                else None
            ),
            "fallback_on": list(v_obj.snapshot.fallback_on),
            "response_cache": v_obj.snapshot.response_cache.model_dump(mode="json"),
            "config_hash": v_obj.snapshot.config_hash,
        })
    if svc.store.active_version:
        v_obj = svc.store.versions.get(svc.store.active_version)
        entry = {"application_id": None, "version": svc.store.active_version}
        if v_obj is not None:
            entry.update({
                "policy_id": v_obj.policy_id,
                "name": v_obj.snapshot.name,
                "smart_routing": (
                    v_obj.snapshot.smart_routing.model_dump(mode="json")
                    if v_obj.snapshot.smart_routing
                    else None
                ),
                "fallback_on": list(v_obj.snapshot.fallback_on),
                "response_cache": v_obj.snapshot.response_cache.model_dump(mode="json"),
                "config_hash": v_obj.snapshot.config_hash,
            })
        active_versions.append(entry)
    mode = get_settings().f03_runtime_drift_mode
    checks = check_active_policies(svc.store, records, fingerprint) if mode == "warn" else []
    log_runtime_checks(checks)
    gateway = getattr(request.app.state, "gateway", None)
    config = gateway._config if isinstance(gateway, ActivePolicyGateway) else ActiveRoutingSettings()
    return {
        "items": items, "next_cursor": None, "active_versions": active_versions,
        "production_gate_available": not isinstance(svc.gate, UnconfiguredGateProvider),
        "runtime_drift_mode": mode,
        "runtime_checks": [check.model_dump(mode="json") for check in checks],
        "runtime_limits": {
            "max_cost_usd": str(config.max_cost_usd),
            "max_input_tokens": config.max_input_tokens,
            "request_timeout_ms": config.request_timeout_ms,
            "attempt_timeout_ms": config.attempt_timeout_ms,
        },
    }


@router.post("/admin/routing-policies", status_code=201)
def create_policy(body: PolicyDraft, actor: AdminDep, svc: ServicesDep, readable_apps: ReadableAppsDep) -> dict:
    if body.application_id is not None and body.application_id not in readable_apps:
        raise not_found("application")
    version = svc.policies.create_policy(actor, body, enforce_unique_app=True)
    return _policy_body(version, svc.store)


@router.patch("/admin/routing-policies/{policy_id}")
def update_policy(policy_id: str, body: PolicyUpdate, actor: AdminDep, svc: ServicesDep) -> dict:
    version = svc.policies.update_policy(actor, policy_id, body)
    return _policy_body(version, svc.store)


@router.get("/admin/routing-policies/{policy_id}/versions")
def list_policy_versions(policy_id: str, actor: AdminDep, svc: ServicesDep) -> dict:
    versions = svc.policies.list_versions(actor, policy_id)
    latest = svc.store.latest_regression([v.version for v in versions]) if isinstance(svc.store, PostgresPolicyStore) else {}
    return {"items": [_policy_body(v, svc.store, latest.get(v.version)) for v in versions], "next_cursor": None}


@router.post("/admin/routing-policies/{policy_id}/validate")
def validate_policy(
    policy_id: str, actor: AdminDep, svc: ServicesDep, version: str | None = None
) -> ValidationResult:
    return svc.policies.validate(actor, policy_id, version)


@router.post("/admin/routing-policies/{policy_id}/activate")
def activate_policy(policy_id: str, body: ActivateRequest, actor: AdminDep, svc: ServicesDep) -> ActivationRecord:
    return svc.activation.activate(actor, policy_id, body)


@router.post("/admin/routing-policies/{policy_id}/deploy")
def deploy_routing_policy(
    policy_id: str, body: SharedPolicyDeployRequest, actor: AdminDep, svc: ServicesDep, readable_apps: ReadableAppsDep,
) -> SharedPolicyDeployment:
    return svc.activation.deploy(actor, policy_id, body, readable_apps)


@router.post("/admin/routing-policies/{policy_id}/rollback")
def rollback_policy(policy_id: str, body: ActivateRequest, actor: AdminDep, svc: ServicesDep) -> ActivationRecord:
    return svc.activation.activate(actor, policy_id, body, rollback=True)


@router.get("/admin/routing-policies/activations")
def list_activations(actor: AdminDep, svc: ServicesDep) -> dict:
    items = [ActivationRecord.model_dump(r, mode="json") for r in svc.activation.history(actor)]
    return {"items": items, "next_cursor": None}


@router.get("/admin/routing-policies/{policy_id}/versions/{version}/snapshot")
def get_candidate_snapshot(policy_id: str, version: str, actor: AdminDep, svc: ServicesDep) -> PolicyVersion:
    return svc.policies.get_version(actor, policy_id, version)


@router.get("/admin/f03/audit")
def list_audit(_actor: AdminDep, svc: ServicesDep, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> dict:
    items = svc.store.audit_history(limit)
    return {"items": [AuditLog.model_dump(row, mode="json") for row in items]}


@router.get("/routing-policy/active")
def get_active_policy(
    actor: ActorDep, svc: ServicesDep, readable_apps: ReadableAppsDep, records: RegressionRecordsDep,
    fingerprint: FingerprintDep, application_id: str | None = None,
) -> dict:
    if application_id is not None and application_id not in readable_apps:
        raise not_found("application")
    if application_id is None and actor.role == "ai_engineer":
        return {"active": None}
    record = svc.activation.get_active_version(application_id)
    if record is None:
        return {"active": None}
    check = None
    if get_settings().f03_runtime_drift_mode == "warn":
        # Policy áp dụng cho app có thể là bản toàn hệ thống.
        scope = application_id if svc.store.active_for(application_id) else None
        check = check_scope(svc.store, scope, records, fingerprint)
    if check is not None:
        log_runtime_checks([check])
    return {
        "active": record.snapshot.model_dump(mode="json") | {"policy_id": record.policy_id},
        "runtime_check": {"status": check.status, "reason": check.reason} if check else None,
    }
