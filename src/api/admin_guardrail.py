"""API for Enterprise Guardrail Policies (1 App = 1 Policy, versioned)."""

from __future__ import annotations

from fastapi import APIRouter

from src.api.admin_policy import ActorDep, AdminDep, ReadableAppsDep, ServicesDep
from src.models.guardrail import (
    GuardrailActivateRequest,
    GuardrailActivationRecord,
    GuardrailPolicyDraft,
    GuardrailPolicyUpdate,
    GuardrailPolicyVersion,
    GuardrailTestRequest,
    GuardrailTestResult,
)
from src.services.guardrail import guardrail_status
from src.services.policy_store import PolicyStore, not_found

router = APIRouter()


def _guardrail_body(v: GuardrailPolicyVersion, store: PolicyStore) -> dict:
    s = v.snapshot
    activated = any(record.version == v.version for record in store.guardrail_activations)
    return {
        "id": v.policy_id,
        "application_id": s.application_id,
        "version": v.version,
        "name": s.name,
        "description": s.description,
        "status": guardrail_status(v.version, store.guardrail_active_for(s.application_id), activated),
        "pii": s.pii.model_dump(mode="json"),
        "prompt_injection": s.prompt_injection.model_dump(mode="json"),
        "egress": s.egress.model_dump(mode="json"),
        "content_filter": s.content_filter.model_dump(mode="json"),
        "output_guard": s.output_guard.model_dump(mode="json"),
        "config_hash": s.config_hash,
        "created_by": v.created_by,
        "created_at": v.created_at.isoformat(),
    }


@router.get("/admin/guardrail-policies/presets")
def list_guardrail_presets(_actor: AdminDep, svc: ServicesDep) -> dict:
    items = [preset.model_dump(mode="json") for preset in svc.guardrails.list_presets()]
    return {"items": items}


@router.get("/admin/guardrail-policies")
def list_guardrail_policies(actor: AdminDep, svc: ServicesDep) -> dict:
    versions = svc.guardrails.list_policies(actor)
    items = [_guardrail_body(v, svc.store) for v in versions]
    active_versions = [
        {"application_id": app_id, "version": version}
        for app_id, version in svc.store.guardrail_active_versions.items()
    ]
    return {"items": items, "active_versions": active_versions, "next_cursor": None}


@router.post("/admin/guardrail-policies", status_code=201)
def create_guardrail_policy(
    body: GuardrailPolicyDraft, actor: AdminDep, svc: ServicesDep, readable_apps: ReadableAppsDep,
) -> dict:
    if body.application_id not in readable_apps:
        raise not_found("application")
    version = svc.guardrails.create_policy(actor, body)
    return _guardrail_body(version, svc.store)


@router.patch("/admin/guardrail-policies/{policy_id}")
def update_guardrail_policy(
    policy_id: str, body: GuardrailPolicyUpdate, actor: AdminDep, svc: ServicesDep,
) -> dict:
    version = svc.guardrails.update_policy(actor, policy_id, body)
    return _guardrail_body(version, svc.store)


@router.get("/admin/guardrail-policies/{policy_id}/versions")
def list_guardrail_versions(policy_id: str, actor: AdminDep, svc: ServicesDep) -> dict:
    versions = svc.guardrails.list_versions(actor, policy_id)
    return {"items": [_guardrail_body(v, svc.store) for v in versions], "next_cursor": None}


@router.post("/admin/guardrail-policies/{policy_id}/activate")
def activate_guardrail_policy(
    policy_id: str, body: GuardrailActivateRequest, actor: AdminDep, svc: ServicesDep,
) -> GuardrailActivationRecord:
    return svc.guardrails.activate(actor, policy_id, body)


@router.post("/admin/guardrail-policies/{policy_id}/rollback")
def rollback_guardrail_policy(
    policy_id: str, body: GuardrailActivateRequest, actor: AdminDep, svc: ServicesDep,
) -> GuardrailActivationRecord:
    return svc.guardrails.activate(actor, policy_id, body, rollback=True)


@router.get("/admin/guardrail-policies/activations")
def list_guardrail_activations(actor: AdminDep, svc: ServicesDep) -> dict:
    items = [GuardrailActivationRecord.model_dump(r, mode="json") for r in svc.guardrails.history(actor)]
    return {"items": items, "next_cursor": None}


@router.post("/admin/guardrail-policies/{policy_id}/test")
def test_guardrail_policy(
    policy_id: str, body: GuardrailTestRequest, actor: AdminDep, svc: ServicesDep,
) -> GuardrailTestResult:
    return svc.guardrails.simulate(actor, policy_id, body)


@router.get("/guardrail-policy/active")
def get_active_guardrail_policy(
    actor: ActorDep, svc: ServicesDep, readable_apps: ReadableAppsDep, application_id: str,
) -> dict:
    if application_id not in readable_apps:
        raise not_found("application")
    record = svc.guardrails.get_active_version(application_id)
    if record is None:
        return {"active": None}
    return {"active": _guardrail_body(record, svc.store)}
