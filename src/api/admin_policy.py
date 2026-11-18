"""API F03 — provider, model, routing policy (Contracts §3.3)."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.requests import Request
from fastapi.responses import JSONResponse

from src.api.deps import get_current_user
from src.models.f02 import User
from src.models.policy import (
    ActivateRequest,
    ActivationRecord,
    Actor,
    Model,
    ModelCreate,
    ModelPublic,
    ModelUpdate,
    PolicyDraft,
    PolicySnapshot,
    PolicyUpdate,
    PolicyVersion,
    Provider,
    ProviderCreate,
    ProviderUpdate,
    ValidationResult,
)
from src.services.activation import ActivationService, GateEvidenceProvider, UnconfiguredGateProvider
from src.services.catalog import CatalogService
from src.services.policy import PolicyService
from src.services.policy_store import PolicyError, PolicyStore


@dataclass
class PolicyServices:
    store: PolicyStore = field(default_factory=PolicyStore)
    gate: GateEvidenceProvider = field(default_factory=UnconfiguredGateProvider)

    def __post_init__(self) -> None:
        self.catalog = CatalogService(self.store)
        self.policies = PolicyService(self.store, self.catalog)
        self.activation = ActivationService(self.store, self.policies, self.gate)


@lru_cache
def get_policy_services() -> PolicyServices:
    return PolicyServices()


def current_actor(user: Annotated[User, Depends(get_current_user)]) -> Actor:
    return Actor(id=user.id, role=user.role)

ActorDep = Annotated[Actor, Depends(current_actor)]
ServicesDep = Annotated[PolicyServices, Depends(get_policy_services)]

router = APIRouter()


def policy_error_handler(request: Request, exc: PolicyError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status,
        content={
            "error": {"code": exc.code, "message": exc.message, "details": exc.details},
            "request_id": request.headers.get("x-request-id"),
        },
    )


def _policy_body(v: PolicyVersion, active_version: str | None) -> dict:
    s = v.snapshot
    return {
        "id": v.policy_id,
        "version": v.version,
        "name": s.name,
        "status": "active" if v.version == active_version else "draft",
        "rules": [r.model_dump(mode="json") for r in s.rules],
        "constraints": s.constraints.model_dump(mode="json"),
        "uncertain_difficulty": s.uncertain_difficulty,
        "on_exhausted": s.on_exhausted,
        "global_fallback_models": list(s.global_fallback_models),
        "config_hash": s.config_hash,
        "created_by": v.created_by,
        "created_at": v.created_at.isoformat(),
    }


# ── providers ──
@router.get("/admin/providers")
def list_providers(actor: ActorDep, svc: ServicesDep) -> dict:
    items = svc.catalog.list_providers(actor)
    return {"items": [Provider.model_dump(p, mode="json") for p in items], "next_cursor": None}


@router.post("/admin/providers", status_code=201)
def create_provider(body: ProviderCreate, actor: ActorDep, svc: ServicesDep) -> Provider:
    return svc.catalog.create_provider(actor, body)


@router.patch("/admin/providers/{provider_id}")
def update_provider(
    provider_id: str, body: ProviderUpdate, actor: ActorDep, svc: ServicesDep
) -> Provider:
    return svc.catalog.update_provider(actor, provider_id, body)


# ── models ──
@router.get("/admin/models")
def list_models(actor: ActorDep, svc: ServicesDep) -> dict:
    items = svc.catalog.list_models(actor)
    return {"items": [Model.model_dump(m, mode="json") for m in items], "next_cursor": None}


@router.post("/admin/models", status_code=201)
def create_model(body: ModelCreate, actor: ActorDep, svc: ServicesDep) -> Model:
    return svc.catalog.create_model(actor, body)


@router.patch("/admin/models/{model_id}")
def update_model(model_id: str, body: ModelUpdate, actor: ActorDep, svc: ServicesDep) -> Model:
    return svc.catalog.update_model(actor, model_id, body)


@router.get("/models")
def list_public_models(_actor: ActorDep, svc: ServicesDep) -> dict:
    """Cả hai vai trò: chỉ model đang dùng được, không lộ cấu hình provider."""
    items = svc.catalog.list_public_models()
    return {"items": [ModelPublic.model_dump(m, mode="json") for m in items], "next_cursor": None}


# ── policies ──
@router.get("/admin/routing-policies")
def list_policies(actor: ActorDep, svc: ServicesDep) -> dict:
    active = svc.store.active_version
    items = [_policy_body(v, active) for v in svc.policies.list_policies(actor)]
    return {"items": items, "next_cursor": None}


@router.post("/admin/routing-policies", status_code=201)
def create_policy(body: PolicyDraft, actor: ActorDep, svc: ServicesDep) -> dict:
    return _policy_body(svc.policies.create_policy(actor, body), svc.store.active_version)


@router.patch("/admin/routing-policies/{policy_id}")
def update_policy(policy_id: str, body: PolicyUpdate, actor: ActorDep, svc: ServicesDep) -> dict:
    return _policy_body(svc.policies.update_policy(actor, policy_id, body), svc.store.active_version)


@router.post("/admin/routing-policies/{policy_id}/validate")
def validate_policy(
    policy_id: str, actor: ActorDep, svc: ServicesDep, version: str | None = None
) -> ValidationResult:
    return svc.policies.validate(actor, policy_id, version)


@router.post("/admin/routing-policies/{policy_id}/activate")
def activate_policy(
    policy_id: str, body: ActivateRequest, actor: ActorDep, svc: ServicesDep
) -> ActivationRecord:
    return svc.activation.activate(actor, policy_id, body)


@router.get("/admin/routing-policies/activations")
def list_activations(actor: ActorDep, svc: ServicesDep) -> dict:
    items = [ActivationRecord.model_dump(r, mode="json") for r in svc.activation.history(actor)]
    return {"items": items, "next_cursor": None}


@router.get("/routing-policy/active")
def get_active_policy(_actor: ActorDep, svc: ServicesDep) -> dict:
    """Cả hai vai trò: policy đang áp dụng (cho toàn hệ thống), không kèm cấu hình nhạy cảm."""
    snapshot: PolicySnapshot | None = svc.activation.get_active_snapshot()
    if snapshot is None:
        return {"active": None}
    return {
        "active": {
            "version": snapshot.version,
            "name": snapshot.name,
            "rules": [r.model_dump(mode="json") for r in snapshot.rules],
            "constraints": snapshot.constraints.model_dump(mode="json"),
        }
    }
