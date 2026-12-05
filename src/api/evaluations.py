"""F05 management API; authentication and execution are server dependencies."""

import base64
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import Field

from src.api.deps import get_current_user, get_readable_app_ids
from src.api.errors import ApiError, error_response
from src.api.observability import _error
from src.config import get_settings
from src.db import is_postgres, open_postgres
from src.models.evaluation import (
    DatasetVersion,
    EvaluationCase,
    EvaluationModel,
    ParetoComparison,
    QualityPublicationRequest,
    RegressionCriteria,
    ReportFilters,
    RubricVersion,
    RunRequest,
)
from src.models.f02 import User
from src.models.observability import Identifier
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_quality import QualityService
from src.services.evaluation_reports import ReportCursorError, ReportService
from src.services.evaluation_repository import (
    EvaluationConflictError,
    EvaluationEgressDeniedError,
    EvaluationValidationError,
)
from src.services.evaluation_runner import EvaluationRunner
from src.services.f03_evidence import F05GateProvider
from src.services.observability_access import (
    CallerContext,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    read_scope,
    require_admin,
)
from src.services.postgres_policy_store import PostgresPolicyStore
from src.services.postgres_regression import PostgresRegressionStore


@dataclass(frozen=True)
class EvaluationIdentity:
    subject_id: str
    context: CallerContext
    registered_app_ids: frozenset[str] | None = None

    def require_app(self, app_id: str) -> None:
        read_scope(self.context, app_id)
        if self.registered_app_ids is not None and app_id not in self.registered_app_ids:
            raise NotFoundError


@dataclass(frozen=True)
class EvaluationSources:
    datasets: DatasetService
    runner: EvaluationRunner | None = None
    auto_work: bool = False
    production_gate: Callable[[PostgresPolicyStore], F05GateProvider] | None = None


class EvaluationsRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def route(request: Request) -> Response:
            try:
                return await handle(request)
            except ApiError as error:
                return _error(error.status, error.code, error.message)
            except UnauthorizedError:
                return _error(401, "UNAUTHORIZED", "Authentication required")
            except ForbiddenError:
                return _error(403, "FORBIDDEN", "Operation requires Platform Admin")
            except NotFoundError:
                return _error(404, "NOT_FOUND", "Resource not found")
            except (RequestValidationError, ReportCursorError):
                return _error(422, "SCHEMA_VALIDATION_ERROR", "Invalid request parameters")
            except EvaluationConflictError:
                return _error(409, "CONFLICT", "Version or idempotency conflict")
            except EvaluationEgressDeniedError:
                return error_response(
                    400, "INVALID_EVALUATION", "External provider calls are not allowed for the evaluation application",
                    details={"reason": "APP_EGRESS_DENIED"},
                )
            except EvaluationValidationError:
                return _error(400, "INVALID_EVALUATION", "Evaluation configuration is not compatible")
            except EvaluationUnavailableError:
                return _error(503, "SERVICE_UNAVAILABLE", "Evaluation dependencies are unavailable")
            except Exception:
                return _error(500, "INTERNAL_ERROR", "Evaluation operation could not be completed")

        return route


class EvaluationUnavailableError(RuntimeError):
    pass


def get_caller(
    user: Annotated[User, Depends(get_current_user)],
    app_ids: Annotated[frozenset[str], Depends(get_readable_app_ids)],
) -> EvaluationIdentity:
    return EvaluationIdentity(user.id, CallerContext(role=user.role, application_ids=app_ids), app_ids)


Identity = Annotated[EvaluationIdentity | None, Depends(get_caller)]


def authorize_admin(caller: Identity) -> EvaluationIdentity:
    require_admin(caller.context if caller else None)
    return caller


Admin = Annotated[EvaluationIdentity, Depends(authorize_admin)]


def get_sources(request: Request, admin: Admin) -> EvaluationSources:
    sources = getattr(request.app.state, "evaluation_sources", None)
    if sources is None:
        raise EvaluationUnavailableError
    return sources


Sources = Annotated[EvaluationSources, Depends(get_sources)]
router = APIRouter(prefix="/admin/evaluations", tags=["Evaluations"], route_class=EvaluationsRoute)
app_router = APIRouter(tags=["Evaluation app reports"], route_class=EvaluationsRoute)


def authenticated(caller: Identity) -> EvaluationIdentity:
    if caller is None:
        raise UnauthorizedError
    return caller


Authenticated = Annotated[EvaluationIdentity, Depends(authenticated)]


def get_shared_sources(request: Request, application_id: Identifier, caller: Authenticated) -> EvaluationSources:
    caller.require_app(application_id)
    sources = getattr(request.app.state, "evaluation_sources", None)
    if sources is None:
        raise EvaluationUnavailableError
    return sources


SharedSources = Annotated[EvaluationSources, Depends(get_shared_sources)]


class ReportQuery(ReportFilters):
    group_by: Literal["task_type", "difficulty", "actual_model"] = "task_type"
    limit: int = Field(default=25, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=512)


ReportParameters = Annotated[ReportQuery, Query()]
ParetoReports = Annotated[list[Identifier] | None, Query(max_length=8)]


def _filters(query: ReportQuery) -> ReportFilters:
    return ReportFilters.model_validate(query.model_dump(include=set(ReportFilters.model_fields)))


def _reports(sources: EvaluationSources) -> ReportService:
    return ReportService(sources.datasets.repository, sources.datasets.repository.clock)


def _report_id(sources: EvaluationSources, run_id: str) -> str:
    run = sources.datasets.repository.run(run_id)
    if run.report is None:
        raise NotFoundError
    return run.report.report_id


class DatasetCreate(EvaluationModel):
    dataset_id: Identifier
    version: Identifier
    kind: Annotated[str, Field(pattern="^(development|held_out)$")]
    owner_id: Identifier
    source_ref: str = Field(min_length=1, max_length=200)
    license_ref: str = Field(min_length=1, max_length=200)
    cases: tuple[EvaluationCase, ...] = Field(min_length=1, max_length=1000)


def dataset_metadata(dataset: DatasetVersion) -> dict:
    return {**dataset.model_dump(mode="json", exclude={"cases"}), "case_count": len(dataset.cases)}


def _position(dataset: DatasetVersion) -> tuple[str, str, str]:
    return dataset.created_at.isoformat(), dataset.dataset_id, dataset.version


@router.get("/options")
def get_options(sources: Sources) -> dict:
    runner = _runner(sources)
    repo = sources.datasets.repository
    rubrics = [
        item.model_dump(mode="json")
        for item in repo.configs("rubric")
        if isinstance(item, RubricVersion) and item.status == "approved" and item.scorer_type == "rule"
    ]
    criteria = [
        item.model_dump(mode="json")
        for item in repo.configs("criteria")
        if isinstance(item, RegressionCriteria) and item.status == "approved"
    ]
    runs = [
        {
            "run_id": item.run_id,
            "kind": item.request.kind,
            "status": item.status,
            "policy_id": item.candidate.policy_id,
            "policy_version": item.candidate.policy_version,
            "dataset_id": item.dataset.dataset_id,
            "dataset_version": item.dataset.version,
            "created_at": item.created_at.isoformat(),
        }
        for item in repo.runs(25)
    ]
    return {
        "execution_mode": runner.execution_mode,
        "execution_profile": runner.profile,
        "rubrics": rubrics,
        "criteria": criteria,
        "runs": runs,
    }


@router.get("/datasets")
def list_datasets(
    sources: Sources, limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> dict:
    items = sorted(sources.datasets.repository.datasets(), key=_position, reverse=True)
    if cursor is not None:
        try:
            position = json.loads(base64.urlsafe_b64decode(cursor).decode())
            if not isinstance(position, list) or len(position) != 3 or not all(isinstance(v, str) for v in position):
                raise ValueError
        except (ValueError, UnicodeError):
            raise RequestValidationError([]) from None
        items = [item for item in items if _position(item) < tuple(position)]
    page = items[:limit]
    next_cursor = None
    if len(items) > limit:
        next_cursor = base64.urlsafe_b64encode(json.dumps(_position(page[-1])).encode()).decode()
    return {"items": [dataset_metadata(item) for item in page], "next_cursor": next_cursor}


@router.post("/datasets", status_code=201)
def create_dataset(body: DatasetCreate, sources: Sources) -> dict:
    return dataset_metadata(sources.datasets.create(body.model_dump(mode="json", exclude_computed_fields=True)))


@router.post("/datasets/{dataset_id}/versions/{version}/publish")
def publish_dataset(dataset_id: Identifier, version: Identifier, sources: Sources) -> dict:
    return dataset_metadata(sources.datasets.publish(dataset_id, version))


def _runner(sources: EvaluationSources) -> EvaluationRunner:
    if sources.runner is None:
        raise EvaluationUnavailableError
    return sources.runner


@router.post("/runs", status_code=202)
def start_run(
    body: RunRequest, admin: Admin, sources: Sources, background: BackgroundTasks,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> dict:
    runner = _runner(sources)
    run = runner.submit(body, actor_id=admin.subject_id, idempotency_key=idempotency_key)
    if sources.auto_work:
        background.add_task(runner.work, run.run_id)
    return {"run_id": run.run_id, "status": run.status}


@router.post("/runs/{run_id}/resume", status_code=202)
def resume_run(run_id: Identifier, sources: Sources, background: BackgroundTasks) -> dict:
    runner = _runner(sources)
    run = runner.resume(run_id)
    if sources.auto_work:
        background.add_task(runner.work, run.run_id)
    return {"run_id": run.run_id, "status": run.status}


def _stored_regression_view(run_id: Identifier) -> dict:
    url = get_settings().database_url
    if not is_postgres(url):
        raise EvaluationUnavailableError
    with open_postgres(url) as conn:
        records = PostgresRegressionStore(conn)
        if not records.configured():
            raise EvaluationUnavailableError
        stored, evidence = records.gate_record(run_id)
    report = stored.report
    binding = stored.binding
    return {
        "run_id": run_id, "status": stored.status, "execution_mode": stored.execution_mode,
        "bindings": {
            "dataset_id": binding.dataset_id, "dataset_version": binding.dataset_version,
            "dataset_hash": binding.dataset_content_hash, "baseline_snapshot_hash": binding.baseline_snapshot_hash,
            "candidate_snapshot_hash": binding.candidate_snapshot_hash, "rubric_hash": binding.rubric_hash,
            "execution_settings": report.execution_settings.model_dump(mode="json"), "scope": binding.scope,
        },
        "progress": {"completed_pairs": report.results[0].total_cases, "expected_pairs": report.results[0].total_cases},
        "safe_error_code": None,
        "resumable": False,
        "report": report.model_dump(mode="json"),
        "regression": evidence.regression.model_dump(mode="json"),
        "evidence": evidence.model_dump(mode="json"),
        "analysis": None,
    }


@router.get("/runs/{run_id}")
def get_run(run_id: Identifier, request: Request, admin: Admin, query: ReportParameters) -> dict:
    if getattr(request.app.state, "evaluation_sources", None) is None:
        return _stored_regression_view(run_id)
    sources = get_sources(request, admin)
    runner = _runner(sources)
    try:
        run, evidence = runner.repository.gate_record(run_id)
    except NotFoundError:
        if is_postgres(get_settings().database_url):
            try:
                return _stored_regression_view(run_id)
            except EvaluationUnavailableError:
                pass
        raise
    rows = runner.repository.results(run_id)
    pair_counts = Counter((row.case_id, row.repetition) for row in rows)
    complete = sum(count == 2 for count in pair_counts.values())
    return {
        "run_id": run.run_id, "status": run.status, "execution_mode": run.execution_mode,
        "bindings": {
            "dataset_id": run.dataset.dataset_id, "dataset_version": run.dataset.version,
            "dataset_hash": run.dataset.content_hash, "baseline_snapshot_hash": run.baseline.snapshot_hash,
            "candidate_snapshot_hash": run.candidate.snapshot_hash, "rubric_hash": run.rubric.content_hash,
            "execution_settings": run.settings.model_dump(mode="json"), "scope": run.scope,
        },
        "progress": {"completed_pairs": complete, "expected_pairs": run.expected_pairs},
        "safe_error_code": run.safe_error_code,
        "resumable": runner.repository.resumable(run.run_id),
        "report": run.report.model_dump(mode="json") if run.report else None,
        "regression": run.report.regression.model_dump(mode="json") if run.report and run.report.regression else None,
        "evidence": evidence.model_dump(mode="json") if evidence else None,
        "analysis": _reports(sources).query(admin.context, run.report.report_id, filters=_filters(query), group_by=query.group_by).model_dump(mode="json") if run.report else None,
    }


class RubricCreate(RubricVersion):
    approved_by: None = None
    status: Literal["draft"] = "draft"
    approved_at: None = None


class CriteriaCreate(RegressionCriteria):
    approved_by: None = None
    status: Literal["draft"] = "draft"
    approved_at: None = None


@router.post("/rubrics", status_code=201)
def create_rubric(body: RubricCreate, sources: Sources) -> dict:
    config = RubricVersion.model_validate(body.model_dump(exclude_computed_fields=True))
    sources.datasets.repository.put_config("rubric", config.version, config)
    return config.model_dump(mode="json")


class ApproveConfigBody(EvaluationModel):
    """Người duyệt được lấy từ phiên đăng nhập."""

@router.post("/rubrics/{version}/approve")
def approve_rubric(version: Identifier, sources: Sources, admin: Admin, body: ApproveConfigBody | None = None) -> dict:
    return sources.datasets.repository.approve_config("rubric", version, approved_by=admin.subject_id).model_dump(mode="json")


@router.post("/criteria", status_code=201)
def create_criteria(body: CriteriaCreate, sources: Sources) -> dict:
    config = RegressionCriteria.model_validate(body.model_dump(exclude_computed_fields=True))
    sources.datasets.repository.put_config("criteria", config.version, config)
    return config.model_dump(mode="json")


@router.post("/criteria/{version}/approve")
def approve_criteria(version: Identifier, sources: Sources, admin: Admin, body: ApproveConfigBody | None = None) -> dict:
    approved = sources.datasets.repository.approve_config("criteria", version, approved_by=admin.subject_id)
    return approved.model_dump(mode="json")


class ShareBody(EvaluationModel):
    application_id: Identifier


@router.post("/reports/{report_id}/shares", status_code=201)
def share_report(report_id: Identifier, body: ShareBody, admin: Admin, sources: Sources):
    admin.require_app(body.application_id)
    return _reports(sources).share(admin.context, report_id, body.application_id, actor_id=admin.subject_id)


@router.delete("/reports/{report_id}/shares/{application_id}", status_code=204)
def revoke_report(report_id: Identifier, application_id: Identifier, admin: Admin, sources: Sources) -> Response:
    admin.require_app(application_id)
    _reports(sources).revoke(admin.context, report_id, application_id)
    return Response(status_code=204)


@router.get("/runs/{run_id}/pareto")
def admin_pareto(
    run_id: Identifier, admin: Admin, sources: Sources, compare: ParetoReports = None,
) -> ParetoComparison:
    return _reports(sources).pareto(admin.context, _report_id(sources, run_id), tuple(compare or ()))


@router.get("/runs/{run_id}/cases")
def report_cases(run_id: Identifier, admin: Admin, sources: Sources, query: ReportParameters):
    page = _reports(sources).cases(admin.context, _report_id(sources, run_id), filters=_filters(query), limit=query.limit, cursor=query.cursor)
    return {"items": page.items, "next_cursor": page.next_cursor}


@router.get("/runs/{run_id}/cases/{case_id}")
def report_case(
    run_id: Identifier, case_id: Identifier, admin: Admin, sources: Sources,
    strategy: Literal["fixed_model", "intelligent_router"], repetition: Annotated[int, Query(ge=1)] = 1,
):
    return _reports(sources).case(admin.context, _report_id(sources, run_id), case_id, strategy, repetition)


@router.get("/runs/{run_id}/export")
def export_report(run_id: Identifier, admin: Admin, sources: Sources, query: ReportParameters):
    return _reports(sources).export(admin.context, _report_id(sources, run_id), filters=_filters(query), group_by=query.group_by)


@app_router.get("/applications/{application_id}/evaluation-reports/{report_id}")
def app_report(application_id: Identifier, report_id: Identifier, caller: Authenticated, sources: SharedSources, query: ReportParameters):
    return _reports(sources).query(caller.context, report_id, application_id=application_id, filters=_filters(query), group_by=query.group_by)


@app_router.get("/applications/{application_id}/evaluation-reports/{report_id}/pareto")
def app_pareto(
    application_id: Identifier, report_id: Identifier, caller: Authenticated, sources: SharedSources,
    compare: ParetoReports = None,
) -> ParetoComparison:
    return _reports(sources).pareto(caller.context, report_id, tuple(compare or ()), application_id=application_id)


@app_router.get("/applications/{application_id}/evaluation-reports/{report_id}/cases")
def app_cases(application_id: Identifier, report_id: Identifier, caller: Authenticated, sources: SharedSources, query: ReportParameters):
    page = _reports(sources).cases(caller.context, report_id, application_id=application_id, filters=_filters(query), limit=query.limit, cursor=query.cursor)
    return {"items": page.items, "next_cursor": page.next_cursor}


@app_router.get("/applications/{application_id}/evaluation-reports/{report_id}/cases/{case_id}")
def app_case(
    application_id: Identifier, report_id: Identifier, case_id: Identifier, caller: Authenticated, sources: SharedSources,
    strategy: Literal["fixed_model", "intelligent_router"], repetition: Annotated[int, Query(ge=1)] = 1,
):
    return _reports(sources).case(caller.context, report_id, case_id, strategy, repetition, application_id=application_id)


@app_router.get("/applications/{application_id}/evaluation-reports/{report_id}/export")
def app_export(application_id: Identifier, report_id: Identifier, caller: Authenticated, sources: SharedSources, query: ReportParameters):
    return _reports(sources).export(caller.context, report_id, application_id=application_id, filters=_filters(query), group_by=query.group_by)


@router.post("/reports/{report_id}/quality-publications", status_code=201)
def publish_quality(report_id: Identifier, body: QualityPublicationRequest, admin: Admin, sources: Sources):
    admin.require_app(body.application_id)
    return QualityService(sources.datasets.repository, sources.datasets.repository.clock).publish(
        admin.context, report_id, body, actor_id=admin.subject_id)
