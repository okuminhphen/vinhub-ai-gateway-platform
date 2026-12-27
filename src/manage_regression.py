"""Run a server-approved held-out regression with the production gateway bindings."""

import argparse
import asyncio
import json
import os
from contextlib import AsyncExitStack
from datetime import UTC, datetime
from decimal import Decimal
from functools import partial
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from time import monotonic, sleep
from typing import TextIO

from openai import AsyncOpenAI
from psycopg.conninfo import conninfo_to_dict

from src.config import Settings, get_settings
from src.db import is_postgres, migrate, open_postgres
from src.models.evaluation import (
    BaselineSnapshot,
    CandidateSnapshot,
    CaseResult,
    DatasetVersion,
    ExecutionOutcome,
    ExecutionRequest,
    ExecutionSettings,
    ModelBinding,
    RegressionCriteria,
    RubricVersion,
    RunRequest,
)
from src.models.f02 import ChatMessage
from src.models.observability import ModelPrice, RequestAttempt
from src.models.policy import PolicyVersion
from src.services.active_gateway import (
    ActivePolicyGateway,
    ActiveRoutingSettings,
    _trace_prices,
    classifier_reasoning_effort,
    resolve_classifier_api_key,
)
from src.services.catalog import CatalogService
from src.services.evaluation_datasets import DatasetService
from src.services.evaluation_gate import RegressionApproval, binding_for_run
from src.services.evaluation_live import (
    IsolatedGatewayExecutor,
    classifier_model_identifier,
    parse_external_egress_apps,
)
from src.services.evaluation_repository import EvaluationValidationError, InMemoryEvaluationRepository
from src.services.evaluation_runner import EvaluationRunner
from src.services.evaluation_scoring import RuleScorer
from src.services.live_demo import LiveDemoSettings
from src.services.local_catalog import OPENAI_BASE_URL
from src.services.observability import InMemoryTraceStore
from src.services.policy import PolicyService
from src.services.postgres_applications import PostgresApplicationStore
from src.services.postgres_policy_store import policy_transaction, read_candidate_snapshot
from src.services.postgres_regression import PostgresRegressionStore
from src.services.prompt_classifier import OpenAIPromptClassifier

PROGRESS_DIR = Path(__file__).resolve().parents[1] / "data" / "evaluation" / "phungapp" / "runs"


def _attempt_progress(attempt: RequestAttempt) -> dict:
    return attempt.model_dump(include={
        "model_id", "attempt_number", "status", "error_code", "latency_ms", "usage", "estimated_cost_usd",
    })


def _progress_json(value: object) -> str:
    """Ghi Decimal thành số JSON ở đúng độ chính xác, kể cả chi phí của attempt."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Số đo tiến độ phải hữu hạn")
        return str(value)
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(key)}:{_progress_json(item)}" for key, item in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(map(_progress_json, value)) + "]"
    return json.dumps(value, allow_nan=False)


def write_progress(stream: TextIO, case_id: str, strategy: str, repetition: int, result: CaseResult | None) -> None:
    entry = {
        "event": "started" if result is None else "result",
        "case_id": case_id,
        "strategy": strategy,
        "repetition": repetition,
    }
    if result is not None:
        entry.update(
            outcome=result.outcome,
            safe_error_code=result.safe_error_code,
            actual_model=result.actual_model,
            routing=result.routing.model_dump(mode="json") if result.routing is not None else None,
            latency_ms=result.latency.value,
            cost_usd=result.cost.value,
            cost_reason=result.cost.reason,
            quality=result.quality.value,
            quality_reason=result.quality.reason,
            safety_violations=result.safety_violations,
            safety_source=result.safety_source,
            attempts=[_attempt_progress(call) for call in result.attempts],
            auxiliary_calls=[_attempt_progress(call) for call in result.auxiliary_calls],
        )
    stream.write(_progress_json(entry) + "\n")
    stream.flush()
    os.fsync(stream.fileno())


class CandidateExecutor:
    def __init__(
        self, settings: Settings, config: ActiveRoutingSettings, candidate: PolicyVersion, *,
        dispatch_interval_ms: int = 0, eval_app_id: str | None = None,
    ) -> None:
        self.settings, self.config, self.candidate = settings, config, candidate
        self.dispatch_interval_ms = dispatch_interval_ms
        self.eval_app_id = eval_app_id
        self._next_dispatch = 0.0
        self._loop: asyncio.Runner | None = None
        self.classifier_id = classifier_model_identifier(config.classifier_model) if self.uses_classifier else None

    def __enter__(self):
        # Do not charge the first measured provider attempt for importing the SDK.
        import_module("litellm")
        self._loop = asyncio.Runner()
        return self

    def __exit__(self, *_):
        if self._loop is not None:
            self._loop.close()
            self._loop = None

    @property
    def uses_classifier(self) -> bool:
        return bool(self.config.classifier_model and resolve_classifier_api_key(self.settings, self.config))

    async def _execute(self, request: ExecutionRequest) -> ExecutionOutcome:
        actual_app_id = self.eval_app_id if request.application_id == "global" and self.eval_app_id else request.application_id
        application = await asyncio.to_thread(
            PostgresApplicationStore(self.settings.database_url).get_app, actual_app_id,
        )
        if application is None or application.status != "active":
            return ExecutionOutcome(outcome="error", safe_error_code="INVALID_EXECUTION")
        async with AsyncExitStack() as resources:
            classifier = None
            classifier_key = (
                await asyncio.to_thread(resolve_classifier_api_key, self.settings, self.config)
                if self.config.classifier_model
                else ""
            )
            if classifier_key:
                client = await resources.enter_async_context(AsyncOpenAI(
                    api_key=classifier_key, base_url=OPENAI_BASE_URL, max_retries=0,
                    timeout=self.config.classifier_timeout_ms / 1000,
                ))
                classifier_kwargs: dict = {
                    "max_output_tokens": self.config.classifier_max_output,
                    "reasoning_effort": classifier_reasoning_effort(self.config.classifier_model),
                    "prompt_version": self.config.classifier_prompt_version,
                }
                if self.config.classifier_detect_injection:
                    classifier_kwargs["detect_injection"] = True
                classifier = OpenAIPromptClassifier(client, self.config.classifier_model, **classifier_kwargs)
            gateway = ActivePolicyGateway(self.settings, self.config, InMemoryTraceStore(), classifier=classifier)
            if gateway.policy_cache is not None:
                resources.callback(gateway.policy_cache.close)
            messages = [ChatMessage(role=item.role, content=item.content) for item in request.messages]
            routing = await asyncio.to_thread(
                gateway.bind_snapshot, self.candidate, actual_app_id, messages, datetime.now(UTC),
            )
            allowed_egress = set(parse_external_egress_apps(self.config.external_egress_app_ids))
            if application.allow_external_egress:
                allowed_egress.add(actual_app_id)
            executor = IsolatedGatewayExecutor(
                routing.policy, routing.providers, classifier=classifier, classifier_model_id=self.classifier_id,
                allowed_external_egress_apps=frozenset(allowed_egress),
                confidence_threshold=self.config.confidence_threshold,
                classifier_timeout_ms=self.config.classifier_timeout_ms,
            )
            run_request = (
                request.model_copy(update={"application_id": actual_app_id})
                if actual_app_id != request.application_id
                else request
            )
            return await executor.run_case(run_request)

    def execute(self, request: ExecutionRequest) -> ExecutionOutcome:
        if self.dispatch_interval_ms:
            delay = self._next_dispatch - monotonic()
            if delay > 0:
                sleep(delay)
        try:
            if self._loop is not None:
                return self._loop.run(self._execute(request))
            return asyncio.run(self._execute(request))
        finally:
            self._next_dispatch = monotonic() + self.dispatch_interval_ms / 1000


def _read_approved_file(path: Path, expected_sha256: str | None) -> bytes:
    raw = path.read_bytes()
    if expected_sha256 is not None and sha256(raw).hexdigest() != expected_sha256.lower():
        raise EvaluationValidationError("Regression input checksum does not match approval")
    return raw


def _app_has_egress(settings: Settings, config: ActiveRoutingSettings, app_id: str | None) -> bool:
    if not app_id:
        return False
    if app_id in parse_external_egress_apps(config.external_egress_app_ids):
        return True
    if not is_postgres(settings.database_url):
        return False
    app = PostgresApplicationStore(settings.database_url).get_app(app_id)
    return bool(app and app.status == "active" and app.allow_external_egress)


def prepare_run(args, settings: Settings, config: ActiveRoutingSettings, candidate: PolicyVersion, existing):
    if getattr(args, "transient_retry_delay_ms", 0) != 0:
        raise EvaluationValidationError("Held-out regression must disable retries of the same model")
    snapshot = candidate.snapshot
    eval_app_id = snapshot.application_id or getattr(args, "eval_app_id", None)
    if not _app_has_egress(settings, config, eval_app_id):
        raise EvaluationValidationError("Candidate is outside the configured application egress scope")
    scope = (snapshot.application_id,) if snapshot.application_id is not None else ("global",)
    repository = InMemoryEvaluationRepository()
    dataset_sha256 = getattr(args, "dataset_sha256", None)
    criteria_sha256 = getattr(args, "criteria_sha256", None)
    data = DatasetVersion.model_validate_json(_read_approved_file(args.dataset, dataset_sha256))
    if data.status != "draft" or data.kind != "held_out" or len({row.lineage_group for row in data.cases}) != len(data.cases):
        raise EvaluationValidationError("A draft held-out dataset with independent cases is required")
    if not any(case.safety_tags for case in data.cases) or any(case.safety_tags and not case.predicates for case in data.cases):
        raise EvaluationValidationError("Held-out safety cases require explicit response assertions")
    datasets = DatasetService(repository)
    dataset = datasets.create(data.model_dump(mode="json", exclude_computed_fields=True))
    datasets.publish(dataset.dataset_id, dataset.version)
    criteria = RegressionCriteria.model_validate_json(_read_approved_file(args.criteria, criteria_sha256))
    if criteria.status != "draft" or criteria.min_samples != len(dataset.cases):
        raise EvaluationValidationError("The approved sample count must match the dataset")
    approved_at = existing.binding.criteria_approved_at if existing else repository.clock()
    if getattr(args, "replace_approval", False):
        if (
            settings.app_env != "development" or not dataset_sha256 or not criteria_sha256 or not existing
            or existing.binding.dataset_id != data.dataset_id or existing.binding.dataset_version == data.version
            or existing.binding.criteria_version != criteria.version
            or existing.binding.criteria_hash != criteria.model_copy(
                update={"status": "approved", "approved_at": approved_at}
            ).content_hash
        ):
            raise EvaluationValidationError("Replace only a development approval for a new checked dataset and unchanged criteria")
        existing = None
    per_request = min(config.max_cost_usd, snapshot.constraints.max_cost_per_request_usd or config.max_cost_usd)
    if per_request * 2 * len(dataset.cases) > args.budget:
        raise EvaluationValidationError("The configured gateway reservation exceeds the approved run budget")
    model = next((item for item in snapshot.models if item.id == args.baseline), None)
    if model is None or any(item.catalog_revision is None for item in snapshot.models):
        raise EvaluationValidationError("Baseline and router models must be present in the pinned catalog")
    rubric = RubricVersion.model_validate({
        "version": "phungapp_binary_v1", "scorer_type": "rule", "scorer_version": "rule_fixture_v1",
        "dimensions": [{"name": "correctness", "minimum": 0, "maximum": 1, "weight": 1, "normalization": "linear"}],
    })
    criteria = criteria.model_copy(update={"status": "approved", "approved_at": approved_at})
    rubric = rubric.model_copy(update={"status": "approved", "approved_at": approved_at})
    repository.put_config("criteria", criteria.version, criteria)
    repository.put_config("rubric", rubric.version, rubric)
    dispatch_interval_ms = getattr(args, "dispatch_interval_ms", 0)
    executor = CandidateExecutor(
        settings, config, candidate, dispatch_interval_ms=dispatch_interval_ms, eval_app_id=eval_app_id,
    )
    dispatch = {"dispatch_interval_ms": dispatch_interval_ms, "transient_retry_delay_ms": 0} if dispatch_interval_ms else {}
    bindings = tuple(ModelBinding(model_id=item.id, revision=item.catalog_revision) for item in snapshot.models)
    prices = tuple(price for item in snapshot.models for price in _trace_prices(item))
    if executor.classifier_id:
        bindings += (ModelBinding(model_id=executor.classifier_id, revision="f01_classifier_v1"),)
        prices += (ModelPrice(
            model_id=executor.classifier_id, effective_from=candidate.created_at,
            input_usd_per_million=config.classifier_price_in, output_usd_per_million=config.classifier_price_out,
        ),)
    runtime_hash = config.fingerprint(
        classifier_available=executor.uses_classifier, environment=settings.app_env,
    )
    baseline = BaselineSnapshot(
        baseline_model_id=model.id, scope=scope,
        model_revisions=tuple(item for item in bindings if item.model_id == model.id),
        effective_config={"strategy": "fixed_model", "f01_runtime_hash": runtime_hash, **dispatch},
    )
    router = CandidateSnapshot(
        policy_id=candidate.policy_id, policy_version=candidate.version, scope=scope, model_revisions=bindings,
        effective_config={
            "strategy": "intelligent_router", "f03_config_hash": snapshot.config_hash, "f01_runtime_hash": runtime_hash,
            **dispatch,
        },
    )
    request = RunRequest(
        kind="regression", dataset_id=dataset.dataset_id, dataset_version=dataset.version,
        baseline_model_id=model.id, policy_id=candidate.policy_id, policy_version=candidate.version,
        rubric_version=rubric.version, criteria_version=criteria.version, execution_profile="live_f01_v1",
    )
    runner = EvaluationRunner(
        repository, executor, RuleScorer(), baseline=baseline, candidate=router, rubric=rubric,
        prices=prices, scope=scope, clock=repository.clock, profile=request.execution_profile, execution_mode="live",
        settings=ExecutionSettings(max_output_tokens=config.max_output_tokens, timeout_ms=config.request_timeout_ms),
    )
    if repository.clock() == approved_at:
        sleep(0.02)  # Keep approval strictly before submission on coarse system clocks.
    template_run = runner.submit(request, actor_id=args.actor_id)
    approval = RegressionApproval(request, binding_for_run(template_run), snapshot.config_hash)
    if existing is not None and existing != approval:
        raise EvaluationValidationError("The saved approval no longer matches this regression configuration")
    runner.regression_approval = approval
    return runner, request, approval


def regression_environment_allowed(settings: Settings, *, local: bool) -> bool:
    if not is_postgres(settings.database_url):
        return False
    if not local:
        return settings.app_env == "production"
    if settings.app_env != "development":
        return False
    connection = conninfo_to_dict(settings.database_url)
    host = connection.get("host", "").lower()
    host_address = connection.get("hostaddr", os.getenv("PGHOSTADDR", ""))
    return (
        host in {"localhost", "127.0.0.1", "::1"}
        and host_address in {"", "127.0.0.1", "::1"}
        and not connection.get("service")
        and not os.getenv("PGSERVICE")
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Execute or purge production F05 regression evidence")
    parser.add_argument("--policy-id")
    parser.add_argument("--version")
    parser.add_argument("--eval-app-id", help="Active application with egress permission for global policy regression")
    parser.add_argument("--actor-id")
    parser.add_argument("--baseline")
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--criteria", type=Path)
    parser.add_argument("--dataset-sha256")
    parser.add_argument("--criteria-sha256")
    parser.add_argument("--replace-approval", action="store_true", help="Use a new dataset version with the same criteria (local only)")
    parser.add_argument("--budget", type=Decimal)
    parser.add_argument("--dispatch-interval-ms", type=int, default=0, help="Pause after each case strategy dispatch")
    parser.add_argument("--transient-retry-delay-ms", type=int, default=0, help="Compatibility flag. Only 0 is accepted.")
    parser.add_argument("--local", action="store_true", help="Run against development PostgreSQL on loopback")
    parser.add_argument("--purge-expired", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    if not regression_environment_allowed(settings, local=args.local) or LiveDemoSettings().enabled:
        parser.error("Use active-policy production PostgreSQL, or --local with development PostgreSQL on loopback")
    migrate(settings.database_url)
    if args.purge_expired:
        with open_postgres(settings.database_url) as conn:
            print(f"Expired F05 records removed: {PostgresRegressionStore(conn).purge(datetime.now(UTC))}")
        return 0
    if not all((args.policy_id, args.version, args.actor_id, args.baseline, args.dataset, args.criteria, args.budget)):
        parser.error("Pass the approved policy, actor, fixed model, held-out dataset, criteria and budget")
    if args.replace_approval and (not args.local or not args.dataset_sha256 or not args.criteria_sha256):
        parser.error("Replacing approval requires --local and both SHA-256 checksums")
    if args.dispatch_interval_ms < 0:
        parser.error("Dispatch interval must be non-negative")
    if not args.budget.is_finite() or args.budget <= 0:
        parser.error("The run budget must be finite and positive")
    with open_postgres(settings.database_url) as lock:
        lock.autocommit = True
        acquired = lock.execute(
            "SELECT pg_try_advisory_lock(135, hashtext(%s)) AS acquired", (args.version,),
        ).fetchone()
        if not acquired or not acquired["acquired"]:
            parser.error("A regression is already running for this policy version")
        return run_regression(parser, args, settings)


def run_regression(parser: argparse.ArgumentParser, args: argparse.Namespace, settings: Settings) -> int:
    candidate = read_candidate_snapshot(settings.database_url, args.policy_id, args.version)
    if candidate is None:
        parser.error("The approved candidate does not exist")
    with policy_transaction(settings.database_url) as store:
        policies = PolicyService(store, CatalogService.for_store(store))
        if not policies.check_snapshot(candidate.snapshot).valid:
            parser.error("The candidate does not match the current catalog")
        eval_app_id = candidate.snapshot.application_id or args.eval_app_id
        if not eval_app_id:
            parser.error("Pass --eval-app-id when running regression for a global policy")
        scope = store.conn.execute("""
            SELECT 1 FROM applications a, users u
            WHERE a.id=%s AND a.status='active' AND u.id=%s AND u.role='platform_admin'
        """, (eval_app_id, args.actor_id)).fetchone()
        if scope is None:
            parser.error("An active scoped application and Platform Admin are required")
        existing = PostgresRegressionStore(store.conn).approval_for(candidate)
    try:
        runner, request, approval = prepare_run(args, settings, ActiveRoutingSettings(), candidate, existing)
    except (ValueError, OSError):
        parser.error("The regression inputs do not match the approved configuration")
    run = runner.submit(request, actor_id=args.actor_id)
    PROGRESS_DIR.mkdir(parents=True, exist_ok=True)
    path = PROGRESS_DIR / f"{run.run_id}.progress.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        with open_postgres(settings.database_url) as conn:
            PostgresRegressionStore(conn).approve(approval)
        print(f"{run.run_id} running", flush=True)
        with runner.executor:
            if not runner.work(run.run_id, progress=partial(write_progress, stream)):
                parser.error("The regression could not produce a complete report")
    completed, evidence = runner.repository.gate_record(run.run_id)
    with open_postgres(settings.database_url) as conn:
        PostgresRegressionStore(conn, lock_reads=True).save(completed, evidence, runner.repository.results(run.run_id))
    print(f"{run.run_id} {evidence.regression.status}")
    return 0 if evidence.eligible_for_production else 1


if __name__ == "__main__":
    raise SystemExit(main())
