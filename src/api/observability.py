"""API F04 (metrics, requests, alerts) và F05 (evaluation) — Contracts §3.4.

Dùng chung dependency xác thực/services với F03 trong `admin_policy`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Body, Query

from src.api.admin_policy import ActorDep, ServicesDep
from src.models.evaluation import (
    Criteria,
    CriteriaCreate,
    DatasetCreate,
    DatasetSummary,
    EvaluationRun,
    RunCreate,
    SharedReport,
)
from src.models.monitoring import (
    Alert,
    AlertThreshold,
    AlertThresholdCreate,
    AlertThresholdUpdate,
    MetricsSummary,
    RequestRecord,
)

router = APIRouter()


def _items(models: list, next_cursor: str | None = None) -> dict:
    return {"items": [m.model_dump(mode="json") for m in models], "next_cursor": next_cursor}


# ── F04: metrics & trace ──
@router.get("/metrics/summary")
def metrics_summary(
    actor: ActorDep, svc: ServicesDep,
    application_id: str | None = None, model_id: str | None = None,
    since: datetime | None = None, until: datetime | None = None,
) -> MetricsSummary:
    return svc.monitoring.summary(
        actor, application_id=application_id, model_id=model_id, since=since, until=until
    )


@router.get("/metrics/by-model")
def metrics_by_model(
    actor: ActorDep, svc: ServicesDep,
    application_id: str | None = None, since: datetime | None = None, until: datetime | None = None,
) -> dict:
    return _items(
        svc.monitoring.by_model(actor, application_id=application_id, since=since, until=until)
    )


@router.get("/requests")
def list_requests(
    actor: ActorDep, svc: ServicesDep,
    application_id: str | None = None, model_id: str | None = None, status: str | None = None,
    since: datetime | None = None, until: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200), cursor: str | None = None,
) -> dict:
    rows, nxt = svc.monitoring.history(
        actor, application_id=application_id, model_id=model_id, status=status,
        since=since, until=until, limit=limit, cursor=cursor,
    )
    return _items(rows, nxt)


@router.get("/requests/{request_id}")
def get_request(request_id: str, actor: ActorDep, svc: ServicesDep) -> RequestRecord:
    return svc.monitoring.trace(actor, request_id)


# ── F04: ngưỡng & cảnh báo ──
@router.get("/admin/alert-thresholds")
def list_thresholds(actor: ActorDep, svc: ServicesDep) -> dict:
    return _items(svc.monitoring.list_thresholds(actor))


@router.post("/admin/alert-thresholds", status_code=201)
def create_threshold(body: AlertThresholdCreate, actor: ActorDep, svc: ServicesDep) -> AlertThreshold:
    return svc.monitoring.create_threshold(actor, body)


@router.patch("/admin/alert-thresholds/{threshold_id}")
def update_threshold(
    threshold_id: str, body: AlertThresholdUpdate, actor: ActorDep, svc: ServicesDep
) -> AlertThreshold:
    return svc.monitoring.update_threshold(actor, threshold_id, body)


@router.post("/admin/alerts/evaluate")
def evaluate_alerts(actor: ActorDep, svc: ServicesDep) -> dict:
    """Kích hoạt đánh giá ngưỡng (về sau do scheduler gọi)."""
    from src.services.policy_store import require_admin

    require_admin(actor)
    return _items(svc.monitoring.evaluate_alerts())


@router.get("/alerts")
def list_alerts(actor: ActorDep, svc: ServicesDep, application_id: str | None = None) -> dict:
    return _items(svc.monitoring.list_alerts(actor, application_id))


# ── F05: evaluation ──
@router.post("/admin/evaluation/datasets", status_code=201)
def create_dataset(body: DatasetCreate, actor: ActorDep, svc: ServicesDep) -> DatasetSummary:
    return svc.evaluation.create_dataset(actor, body)


@router.get("/admin/evaluation/datasets")
def list_datasets(actor: ActorDep, svc: ServicesDep) -> dict:
    return _items(svc.evaluation.list_datasets(actor))


@router.post("/admin/evaluation/criteria", status_code=201)
def register_criteria(body: CriteriaCreate, actor: ActorDep, svc: ServicesDep) -> Criteria:
    return svc.evaluation.register_criteria(actor, body)


@router.post("/admin/evaluation/runs", status_code=201)
async def create_run(body: RunCreate, actor: ActorDep, svc: ServicesDep) -> EvaluationRun:
    return await svc.evaluation.run(actor, body)


@router.get("/admin/evaluation/runs")
def list_runs(actor: ActorDep, svc: ServicesDep) -> dict:
    return _items(svc.evaluation.list_runs(actor))


@router.get("/admin/evaluation/runs/{run_id}")
def get_run(run_id: str, actor: ActorDep, svc: ServicesDep) -> EvaluationRun:
    return svc.evaluation.get_run(actor, run_id)


@router.post("/admin/evaluation/runs/{run_id}/share")
def share_run(run_id: str, app_ids: Annotated[list[str], Body()], actor: ActorDep, svc: ServicesDep) -> EvaluationRun:
    return svc.evaluation.share(actor, run_id, app_ids)


@router.get("/evaluation/reports")
def list_reports(actor: ActorDep, svc: ServicesDep) -> dict:
    return _items(svc.evaluation.list_shared(actor))


@router.get("/evaluation/reports/{run_id}")
def get_report(run_id: str, actor: ActorDep, svc: ServicesDep) -> SharedReport:
    return svc.evaluation.get_shared(actor, run_id)


__all__ = ["router", "Alert"]
