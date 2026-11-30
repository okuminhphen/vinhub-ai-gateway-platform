"""Scoped quality publication and provenance projection for the F04 read port."""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from src.models.evaluation import (
    CaseResult,
    Coverage,
    ModelBinding,
    QualityModelBinding,
    QualityObservation,
    QualityPublicationPolicy,
    QualityPublicationRequest,
    RubricVersion,
    content_hash,
)
from src.models.observability import QualityScore
from src.services.evaluation_repository import EvaluationRepository, EvaluationValidationError
from src.services.observability_access import CallerContext, NotFoundError, read_scope, require_admin


def scored_responses(
    rows: Iterable[CaseResult], *, run_id: str, binding: ModelBinding, rubric: RubricVersion,
) -> list[Decimal]:
    rubric_hash = rubric.content_hash
    scores = []
    for row in rows:
        if (row.run_id != run_id or row.actual_model_revision != binding.revision
                or row.rubric_hash != rubric_hash or row.scorer_version != rubric.scorer_version
                or row.quality.source != rubric.scorer_version):
            raise EvaluationValidationError("Case scoring or model binding mismatch")
        if row.quality.value is not None:
            scores.append(row.quality.value)
    return scores


D08_TTL_SECONDS = 7 * 86_400


def is_live_publication_policy(policy: QualityPublicationPolicy) -> bool:
    return (
        policy.allowed_execution_modes == ("live",)
        and policy.minimum_coverage == 1
        and policy.ttl_seconds == D08_TTL_SECONDS
    )


def observation_matches_policy(
    observation: QualityObservation, policy: QualityPublicationPolicy, now: datetime,
) -> bool:
    coverage = observation.coverage
    return (
        policy.status == "approved"
        and observation.score is not None
        and (observation.source_type != "live" or is_live_publication_policy(policy))
        and observation.source_type in policy.allowed_execution_modes
        and observation.strategy == policy.strategy
        and observation.publication_policy_version == policy.version
        and observation.publication_policy_hash == policy.content_hash
        and (observation.rubric_version, observation.rubric_hash) == (policy.rubric_version, policy.rubric_hash)
        and coverage.available >= policy.min_samples
        and coverage.expected > 0
        and Decimal(coverage.available) / coverage.expected >= policy.minimum_coverage
        and observation.evaluated_at <= observation.published_at <= now < observation.valid_until
        and observation.valid_until == observation.evaluated_at + timedelta(seconds=policy.ttl_seconds)
    )


class QualityService:
    def __init__(self, repository: EvaluationRepository, clock: Callable[[], datetime]):
        self.repository, self.clock = repository, clock

    def publish(self, caller, report_id: str, request: QualityPublicationRequest, *, actor_id: str) -> QualityObservation:
        require_admin(caller)
        run, _ = self.repository.report_record(report_id, request.application_id)
        if (run.request.kind != "benchmark" or run.dataset.kind != "development" or run.status != "completed"
                or run.rubric.status != "approved" or run.completed_at is None or run.report is None):
            raise EvaluationValidationError("Only completed development reports can publish quality")
        run, rows = self.repository.report_record(report_id, request.application_id, require_share=True)
        grant = self.repository.report_grant(report_id, request.application_id)
        if grant is None or grant.revoked_at is not None:
            raise NotFoundError
        try:
            policy = self.repository.config("quality_policy", request.publication_policy_version)
        except NotFoundError:
            raise EvaluationValidationError("Unknown publication policy") from None
        if (not isinstance(policy, QualityPublicationPolicy) or policy.status != "approved"
                or policy.strategy != request.strategy or run.rubric.version != request.rubric_version
                or (policy.rubric_version, policy.rubric_hash) != (run.rubric.version, run.rubric.content_hash)
                or run.execution_mode not in policy.allowed_execution_modes):
            raise EvaluationValidationError("Incompatible quality provenance")
        if run.execution_mode not in {"live", "fixture"} or (
            run.execution_mode == "live" and not is_live_publication_policy(policy)
        ):
            raise EvaluationValidationError("Live quality requires a D08 publication policy")
        snapshot = run.baseline if request.strategy == "fixed_model" else run.candidate
        binding = next((binding for binding in snapshot.model_revisions if binding.model_id == request.model_id), None)
        selected = [row for row in rows if row.strategy == request.strategy and row.actual_model == request.model_id and row.outcome == "success"]
        if binding is None or not selected:
            raise NotFoundError
        scores = scored_responses(selected, run_id=run.run_id, binding=binding, rubric=run.rubric)
        if run.execution_mode == "live" and (len(scores) != len(selected) or len(scores) < policy.min_samples):
            raise EvaluationValidationError("Live quality requires complete score coverage")
        fingerprint = binding.configuration_hash
        if fingerprint is None:
            if run.execution_mode != "fixture":
                raise EvaluationValidationError("Approved model configuration fingerprint is required")
            fingerprint = content_hash({"model_id": binding.model_id, "revision": binding.revision})
        key = (report_id, request.application_id, request.strategy, request.model_id, binding.revision, fingerprint,
               run.rubric.content_hash, policy.version, grant.grant_id)
        now = self.clock()
        valid_until = run.completed_at + timedelta(seconds=policy.ttl_seconds)
        if now >= valid_until:
            raise EvaluationValidationError("Quality source has expired")
        previous = self.repository.existing_quality(key)
        if previous is not None:
            return previous
        observation_id = f"quality_{uuid4().hex}"
        observation = QualityObservation(
            observation_id=observation_id, source=observation_id, report_id=report_id, run_id=run.run_id,
            application_id=request.application_id, grant_id=grant.grant_id, model_id=request.model_id,
            model_revision=binding.revision, model_configuration_hash=fingerprint, strategy=request.strategy,
            rubric_version=run.rubric.version, rubric_hash=run.rubric.content_hash,
            scorer_version=run.rubric.scorer_version, calibration_ref=run.rubric.calibration_ref,
            dataset_id=run.dataset.dataset_id, dataset_version=run.dataset.version, dataset_hash=run.dataset.content_hash,
            dataset_split="development", score=sum(scores, Decimal(0))/len(scores) if scores else None,
            coverage=Coverage(available=len(scores), expected=len(selected)), source_type=run.execution_mode,
            evaluated_at=run.completed_at, published_at=now, valid_until=valid_until,
            published_by=actor_id, publication_policy_version=policy.version, publication_policy_hash=policy.content_hash,
        )
        return self.repository.publish_quality(observation)

    def resolve_quality(
        self, caller: CallerContext | None, app_ids: Iterable[str], model_bindings: Iterable[QualityModelBinding],
        publication_policy: QualityPublicationPolicy, now_utc: datetime,
    ) -> tuple[QualityScore, ...]:
        scope = read_scope(caller)
        allowed = frozenset(app_ids) if scope is None else frozenset(app_ids) & scope
        if now_utc.tzinfo is None or now_utc.utcoffset() is None:
            raise ValueError("Quality resolver time must include a timezone")
        now_utc = now_utc.astimezone(UTC)
        try:
            approved = self.repository.config("quality_policy", publication_policy.version)
        except NotFoundError:
            return ()
        if approved != publication_policy or publication_policy.status != "approved":
            return ()
        bindings = {(binding.application_id, binding.model_id): binding for binding in model_bindings if binding.application_id in allowed}
        chosen = {}
        for observation in sorted(self.repository.quality_records(allowed),
                                  key=lambda item: (item.evaluated_at, item.published_at, item.observation_id), reverse=True):
            binding = bindings.get((observation.application_id, observation.model_id))
            if (
                binding is None
                or not observation_matches_policy(observation, publication_policy, now_utc)
                or observation.model_revision != binding.revision
                or observation.model_configuration_hash != binding.configuration_hash
            ):
                continue
            chosen.setdefault((observation.application_id, observation.model_id), observation)
        return tuple(QualityScore(application_id=item.application_id, model_id=item.model_id, score=float(item.score),
                                  source=item.source, source_type=item.source_type)
                     for _, item in sorted(chosen.items()))

    def observation(self, caller: CallerContext | None, source: str) -> QualityObservation:
        scope = read_scope(caller)
        observation = next((item for item in self.repository.quality_records(scope) if item.source == source), None)
        if observation is None:
            raise NotFoundError
        return observation
