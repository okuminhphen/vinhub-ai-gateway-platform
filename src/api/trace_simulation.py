"""F04/F05 Management API for quantitative trace simulation, diagnostics & F03 draft creation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import Field, model_validator

from src.api.admin_policy import (
    AdminDep,
    ReadableAppsDep,
    ServicesDep,
    _memory_policy_store,
    _policy_body,
)
from src.api.observability import (
    Caller,
    ObservabilityRoute,
    Sources,
    WindowFilters,
    _check_application,
)
from src.config import get_settings
from src.db import is_postgres
from src.models.observability import Identifier
from src.models.policy import PolicyDraft, PolicyUpdate
from src.models.trace_simulation import (
    CreateDraftFromSimulationRequest,
    TraceDiagnosticsResponse,
    TraceSimulationRequest,
    TraceSimulationResponse,
)
from src.services.observability_access import read_scope
from src.services.policy_store import PolicyError, not_found
from src.services.smart_routing.contracts import ModelCapabilityProfile
from src.services.smart_routing.model_registry import DynamicModelRegistry
from src.services.trace_diagnostics import run_trace_diagnostics
from src.services.trace_simulation import run_trace_simulation

router = APIRouter(tags=["Trace Simulation & Diagnostics"], route_class=ObservabilityRoute)


class DiagnosticsFilters(WindowFilters):
    policy_version: Identifier | None = None
    sample_limit: int = Field(default=2000, ge=1, le=5000)

    @model_validator(mode="after")
    def _check_max_window(self) -> DiagnosticsFilters:
        if self.start is not None and self.end is not None and (self.end - self.start).days > 30:
            raise ValueError("Diagnostics window cannot exceed 30 days")
        return self


def _load_catalog_profiles(at: datetime | None = None) -> dict[str, ModelCapabilityProfile]:
    """Read-only catalog profile lookup (works on both PostgreSQL and in-memory store)."""
    try:
        url = get_settings().database_url
        if is_postgres(url):
            registry = DynamicModelRegistry.for_postgres(url)
        else:
            registry = DynamicModelRegistry(store=_memory_policy_store())
        return {profile.model_id: profile for profile in registry.list_profiles(include_disabled=False, at=at)}
    except Exception:  # noqa: BLE001 — fallback cleanly to trace-derived profiles
        return {}


@router.post("/observability/simulations/run")
def run_simulation(
    body: TraceSimulationRequest,
    caller: Caller,
    sources: Sources,
) -> TraceSimulationResponse:
    _check_application(sources, body.application_id)
    scope = read_scope(caller, body.application_id)
    quality = sources.quality(scope) if callable(sources.quality) else sources.quality
    profiles = _load_catalog_profiles(at=body.end or datetime.now(UTC))
    return run_trace_simulation(
        sources.store,
        caller,
        sources.pricing,
        body,
        quality=quality,
        catalog_profiles=profiles,
    )


@router.get("/observability/diagnostics")
def diagnostics(
    caller: Caller,
    sources: Sources,
    filters: Annotated[DiagnosticsFilters, Query()],
) -> TraceDiagnosticsResponse:
    _check_application(sources, filters.application_id)
    return run_trace_diagnostics(
        sources.store,
        caller,
        sources.pricing,
        application_id=filters.application_id,
        start=filters.start,
        end=filters.end,
        policy_version=filters.policy_version,
        sample_limit=filters.sample_limit,
        provider_lookup=sources.provider_lookup,
    )


# Dedicated admin router (uses default FastAPI error / PolicyError handler from main.py)
admin_router = APIRouter(tags=["Trace Simulation & Diagnostics"])


@admin_router.post(
    "/admin/applications/{application_id}/simulations/create-draft",
    status_code=201,
)
def create_draft_from_simulation(
    application_id: Identifier,
    body: CreateDraftFromSimulationRequest,
    actor: AdminDep,
    svc: ServicesDep,
    readable_apps: ReadableAppsDep,
) -> dict:
    if application_id not in readable_apps:
        raise not_found("ứng dụng")

    existing_policy_id: str | None = body.policy_id
    with svc.store.lock:
        if existing_policy_id is not None:
            meta = svc.store.policies.get(existing_policy_id)
            if meta is None or not meta.versions:
                raise not_found("policy")
            latest = svc.store.versions[meta.versions[-1]].snapshot
            if latest.application_id != application_id:
                raise PolicyError(409, "POLICY_SCOPE_MISMATCH", "Policy không thuộc ứng dụng này.")
        else:
            for meta in svc.store.policies.values():
                if meta.versions:
                    latest = svc.store.versions[meta.versions[-1]].snapshot
                    if latest.application_id == application_id:
                        existing_policy_id = meta.id
                        break

    resolved_objective = body.objective
    if body.blocked_model_ids:
        blocked = set(body.blocked_model_ids)
        if resolved_objective.allowed_model_ids:
            remaining = tuple(mid for mid in resolved_objective.allowed_model_ids if mid not in blocked)
        else:
            with svc.store.lock:
                remaining = tuple(
                    sorted(m.id for m in svc.store.models.values() if m.enabled and m.id not in blocked)
                )
        if not remaining:
            raise PolicyError(
                422,
                "NO_ELIGIBLE_MODELS",
                "Không còn model khả dụng sau khi loại trừ các model bị chặn.",
            )
        resolved_objective = resolved_objective.model_copy(update={"allowed_model_ids": remaining})

    if existing_policy_id is not None:
        version = svc.policies.update_policy(
            actor,
            existing_policy_id,
            PolicyUpdate(name=body.name, rules=[], smart_routing=resolved_objective),
        )
    else:
        active = svc.activation.get_active_version(application_id)
        base_snapshot = active.snapshot if active is not None else None
        draft = PolicyDraft(
            name=body.name,
            application_id=application_id,
            rules=[],
            smart_routing=resolved_objective,
            constraints=base_snapshot.constraints if base_snapshot else PolicyDraft.model_fields["constraints"].default_factory(),
            response_cache=(
                base_snapshot.response_cache
                if (base_snapshot and base_snapshot.application_id == application_id)
                else PolicyDraft.model_fields["response_cache"].default_factory()
            ),
            on_exhausted=base_snapshot.on_exhausted if base_snapshot else "error",
            fallback_on=base_snapshot.fallback_on if base_snapshot else PolicyDraft.model_fields["fallback_on"].default,
            injection_action=base_snapshot.injection_action if base_snapshot else "flag",
        )
        version = svc.policies.create_policy(actor, draft, enforce_unique_app=True)

    svc.store.record_audit(
        actor,
        "policy.draft_from_simulation",
        "policy_version",
        version.version,
        after={
            "policy_id": version.policy_id,
            "application_id": application_id,
            "scenario_id": body.scenario_id,
            "blocked_model_ids": list(body.blocked_model_ids),
            "reason": body.reason,
        },
    )
    return _policy_body(version, svc.store)
