"""App-scoped management for F05 routing experiments."""

from fastapi import APIRouter

from src.core.config import get_settings
from src.core.db import open_postgres
from src.evaluation.advisor.api import AdvisorRoute, Key, app_scope
from src.evaluation.experiments.service import (
    create_experiment,
    decide_experiment,
    experiment_report,
    select_experiment,
)
from src.models.observability import Identifier
from src.models.routing_experiments import ExperimentAction, ExperimentInput
from src.policy.adapters.postgres_store import PostgresPolicyStore
from src.policy.api import AdminDep, FingerprintDep, ReadableAppsDep, ServicesDep
from src.policy.store import PolicyError

router = APIRouter(prefix="/admin/applications/{application_id}/routing-experiments",
                   tags=["Routing Experiments"], route_class=AdvisorRoute)


def _write_scope(app_id, readable, svc, fingerprint):
    app_scope(app_id, readable)
    if not isinstance(svc.store, PostgresPolicyStore) or not fingerprint:
        raise PolicyError(503, "SERVICE_UNAVAILABLE", "Routing experiments require the active-policy Gateway.")
    return svc.store.conn


@router.get("")
def experiments(application_id: Identifier, _actor: AdminDep, readable: ReadableAppsDep) -> dict:
    with open_postgres(app_scope(application_id, readable)) as conn:
        rows = conn.execute("""
            SELECT id, status, created_at FROM f05_routing_experiments WHERE application_id = %s
            ORDER BY created_at DESC LIMIT 30
        """, (application_id,)).fetchall()
    return {"items": rows}


@router.post("", status_code=201)
def create(application_id: Identifier, body: ExperimentInput, actor: AdminDep, readable: ReadableAppsDep,
           svc: ServicesDep, fingerprint: FingerprintDep) -> dict:
    conn = _write_scope(application_id, readable, svc, fingerprint)
    row = create_experiment(conn, actor, application_id, body, svc.policies, svc.activation, fingerprint)
    return experiment_report(conn, row)


@router.get("/{experiment_id}")
def report(application_id: Identifier, experiment_id: Identifier, _actor: AdminDep, readable: ReadableAppsDep) -> dict:
    with open_postgres(app_scope(application_id, readable)) as conn:
        return experiment_report(conn, select_experiment(conn, application_id, experiment_id))


@router.post("/{experiment_id}/start")
def start(application_id: Identifier, experiment_id: Identifier, body: ExperimentAction, key: Key, actor: AdminDep,
          readable: ReadableAppsDep, svc: ServicesDep, fingerprint: FingerprintDep) -> dict:
    conn = _write_scope(application_id, readable, svc, fingerprint)
    row = decide_experiment(conn, actor, application_id, experiment_id, "start", body, key, svc.policies,
                            svc.activation, fingerprint, get_settings())
    return experiment_report(conn, row)


@router.post("/{experiment_id}/stop")
def stop_experiment(
    application_id: Identifier, experiment_id: Identifier, body: ExperimentAction, key: Key, actor: AdminDep,
    readable: ReadableAppsDep, svc: ServicesDep, fingerprint: FingerprintDep,
) -> dict:
    conn = _write_scope(application_id, readable, svc, fingerprint)
    row = decide_experiment(conn, actor, application_id, experiment_id, "stop", body, key, svc.policies,
                            svc.activation, fingerprint, get_settings())
    return experiment_report(conn, row)

