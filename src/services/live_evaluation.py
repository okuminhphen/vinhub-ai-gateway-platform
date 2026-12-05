"""Live F03-F05 bridge: resolves policy snapshots, approvals, and isolated F01 execution per run."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from src.config import Settings
from src.db import open_postgres
from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    CaseResult,
    DatasetVersion,
    ExecutionSettings,
    GateEvidence,
    ModelBinding,
    RegressionCriteria,
    RubricVersion,
    Run,
    RunRequest,
)
from src.models.observability import ModelPrice
from src.models.policy import PolicyVersion
from src.services.active_gateway import ActiveRoutingSettings, _trace_prices, resolve_classifier_api_key
from src.services.catalog import CatalogService
from src.services.evaluation_gate import RegressionApproval, binding_for_run
from src.services.evaluation_live import classifier_model_identifier, parse_external_egress_apps
from src.services.evaluation_repository import EvaluationEgressDeniedError, EvaluationValidationError
from src.services.evaluation_runner import ExecutionPort
from src.services.manage_regression_support import build_candidate_executor
from src.services.policy import PolicyService
from src.services.postgres_observability import model_catalog_binding
from src.services.postgres_policy_store import policy_transaction, read_candidate_snapshot
from src.services.postgres_regression import PostgresRegressionStore


@dataclass(frozen=True)
class LiveSubmission:
    baseline: BaselineSnapshot
    candidate: CandidateSnapshot
    prices: tuple[ModelPrice, ...]
    scope: tuple[str, ...]
    settings: ExecutionSettings
    approval: RegressionApproval | None = None


class LiveEvaluationBackend(Protocol):
    def resolve_submission(
        self,
        request: RunRequest,
        dataset: DatasetVersion,
        rubric: RubricVersion,
        criteria: RegressionCriteria | None,
        *,
        actor_id: str,
        now: datetime,
    ) -> LiveSubmission: ...

    def executor_for(self, run: Run) -> ExecutionPort: ...

    def on_completed(
        self,
        run: Run,
        evidence: GateEvidence | None,
        results: tuple[CaseResult, ...],
    ) -> None: ...


class LiveEvaluationResolver:
    """Resolves F03 candidate/baseline snapshots and records live regression approvals/evidence."""

    def __init__(
        self,
        settings: Settings,
        routing_config: ActiveRoutingSettings,
        *,
        classifier_available: bool | None = None,
        executor_factory: Callable[[PolicyVersion], ExecutionPort] | None = None,
    ) -> None:
        self.settings = settings
        self.config = routing_config
        self._classifier_available = classifier_available
        self._executor_factory = executor_factory

    @property
    def uses_classifier(self) -> bool:
        if self._classifier_available is not None:
            return self._classifier_available
        return bool(
            self.config.external_egress_app_ids.strip()
            and self.config.classifier_model
            and resolve_classifier_api_key(self.settings, self.config)
        )

    @property
    def routing_fingerprint(self) -> str:
        return self.config.fingerprint(
            classifier_available=self.uses_classifier,
            environment=self.settings.app_env,
        )

    def resolve_submission(
        self,
        request: RunRequest,
        dataset: DatasetVersion,
        rubric: RubricVersion,
        criteria: RegressionCriteria | None,
        *,
        actor_id: str,
        now: datetime,
    ) -> LiveSubmission:
        candidate = read_candidate_snapshot(
            self.settings.database_url, request.policy_id, request.policy_version,
        )
        if candidate is None:
            raise EvaluationValidationError("Candidate policy version does not exist")
        snapshot = candidate.snapshot
        egress_apps = parse_external_egress_apps(self.config.external_egress_app_ids)
        if snapshot.application_id is not None:
            eval_app_ids = (snapshot.application_id,)
            scope = eval_app_ids
        else:
            eval_app_ids = tuple(sorted({case.application_id for case in dataset.cases}))
            scope = ("global",) if request.kind == "regression" else eval_app_ids
        if not eval_app_ids or any(app_id not in egress_apps for app_id in eval_app_ids):
            raise EvaluationEgressDeniedError("Candidate scope is outside F01_EXTERNAL_EGRESS_APP_IDS")

        with policy_transaction(self.settings.database_url) as store:
            policies = PolicyService(store, CatalogService.for_store(store))
            if not policies.check_snapshot(snapshot).valid:
                raise EvaluationValidationError("Candidate policy snapshot is invalid for the current catalog")
            admin_ok = store.conn.execute(
                "SELECT 1 FROM users WHERE id = %s AND role = 'platform_admin'",
                (actor_id,),
            ).fetchone()
            if admin_ok is None:
                raise EvaluationValidationError("Platform Admin actor is required")
            active_rows = store.conn.execute(
                "SELECT id FROM applications WHERE id = ANY(%s) AND status = 'active'",
                (list(eval_app_ids),),
            ).fetchall()
            if {row["id"] for row in active_rows} != set(eval_app_ids):
                raise EvaluationValidationError("All scoped applications must be active")
            quality_bindings = {}
            if request.kind == "benchmark":
                for item in snapshot.models:
                    binding = model_catalog_binding(store.conn, item.id)
                    if binding is None:
                        raise EvaluationValidationError("Benchmark model is missing from the catalog")
                    quality_bindings[item.id] = ModelBinding(
                        model_id=item.id, revision=binding[0], configuration_hash=binding[1],
                    )

        baseline_model = next((item for item in snapshot.models if item.id == request.baseline_model_id), None)
        if baseline_model is None or any(item.catalog_revision is None for item in snapshot.models):
            raise EvaluationValidationError("Baseline and router models must be pinned in the policy snapshot")

        bindings = tuple(
            quality_bindings.get(item.id) or ModelBinding(model_id=item.id, revision=item.catalog_revision)
            for item in snapshot.models
        )
        prices = tuple(price for item in snapshot.models for price in _trace_prices(item))
        if self.uses_classifier:
            classifier_id = classifier_model_identifier(self.config.classifier_model)
            bindings += (ModelBinding(model_id=classifier_id, revision="f01_classifier_v1"),)
            prices += (
                ModelPrice(
                    model_id=classifier_id,
                    effective_from=candidate.created_at,
                    input_usd_per_million=self.config.classifier_price_in,
                    output_usd_per_million=self.config.classifier_price_out,
                ),
            )

        runtime_hash = self.routing_fingerprint
        baseline = BaselineSnapshot(
            baseline_model_id=baseline_model.id,
            scope=scope,
            model_revisions=tuple(item for item in bindings if item.model_id == baseline_model.id),
            effective_config={"strategy": "fixed_model", "f01_runtime_hash": runtime_hash},
        )
        router = CandidateSnapshot(
            policy_id=candidate.policy_id,
            policy_version=candidate.version,
            scope=scope,
            model_revisions=bindings,
            effective_config={
                "strategy": "intelligent_router",
                "f03_config_hash": snapshot.config_hash,
                "f01_runtime_hash": runtime_hash,
            },
        )
        exec_settings = ExecutionSettings(
            temperature=0.0,
            max_output_tokens=self.config.max_output_tokens,
            timeout_ms=self.config.request_timeout_ms,
        )

        approval: RegressionApproval | None = None
        if request.kind == "regression":
            if len({row.lineage_group for row in dataset.cases}) != len(dataset.cases):
                raise EvaluationValidationError("Held-out regression requires independent lineage groups")
            if any(case.safety_tags and not case.predicates for case in dataset.cases):
                raise EvaluationValidationError("Held-out safety cases require explicit response assertions")
            preview = Run(
                run_id="eval_preview",
                actor_id=actor_id,
                request=request,
                execution_mode="live",
                scope=scope,
                dataset=dataset,
                baseline=baseline,
                candidate=router,
                rubric=rubric,
                criteria=criteria,
                prices=prices,
                settings=exec_settings,
                created_at=now,
            )
            approval = RegressionApproval(request, binding_for_run(preview), snapshot.config_hash)
            with open_postgres(self.settings.database_url) as conn:
                PostgresRegressionStore(conn).approve(approval)

        return LiveSubmission(
            baseline=baseline,
            candidate=router,
            prices=prices,
            scope=scope,
            settings=exec_settings,
            approval=approval,
        )

    def executor_for(self, run: Run) -> ExecutionPort:
        candidate = read_candidate_snapshot(
            self.settings.database_url, run.candidate.policy_id, run.candidate.policy_version,
        )
        if candidate is None:
            raise EvaluationValidationError("Candidate policy version no longer exists")
        if self._executor_factory is not None:
            return self._executor_factory(candidate)
        return build_candidate_executor(self.settings, self.config, candidate)

    def on_completed(
        self,
        run: Run,
        evidence: GateEvidence | None,
        results: tuple[CaseResult, ...],
    ) -> None:
        if (
            run.execution_mode == "live"
            and run.request.kind == "regression"
            and evidence is not None
            and run.production_approved
        ):
            with open_postgres(self.settings.database_url) as conn:
                PostgresRegressionStore(conn, lock_reads=True).save(run, evidence, results)
