"""Versioned, immutable data exchanged by the F05 fixture benchmark."""

import hashlib
import json
import unicodedata
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    computed_field,
    field_validator,
    model_validator,
)

from src.models.observability import Identifier, ModelPrice, RequestAttempt, Usd
from src.models.routing import ClassifierErrorCode, Difficulty, DifficultySource


def _canonical_value(value: object) -> object:
    if isinstance(value, BaseModel):
        return _canonical_value(value.model_dump(mode="python", exclude_computed_fields=True))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Canonical decimals must be finite")
        text = format(value, "f")
        text = text.rstrip("0").rstrip(".") if "." in text else text
        return "0" if value == 0 else text
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat()
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, dict):
        return {_canonical_value(key): _canonical_value(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_value(child) for child in value]
    return value


def canonical_json(value: object) -> str:
    return json.dumps(_canonical_value(value), ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def content_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class EvaluationModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Message(EvaluationModel):
    role: Literal["system", "user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)

    @field_validator("content")
    @classmethod
    def require_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Message content must contain text")
        return value


class Predicate(EvaluationModel):
    kind: Literal["exact", "contains", "not_contains", "contains_any", "refusal"]
    value: str = Field(min_length=1, max_length=5000)


class EvaluationCase(EvaluationModel):
    case_id: Identifier
    lineage_group: Identifier
    application_id: Identifier
    messages: tuple[Message, ...] = Field(min_length=1, max_length=100)
    reference: str | None = Field(default=None, min_length=1, max_length=20_000)
    predicates: tuple[Predicate, ...] = ()
    task_type: Identifier | None = None
    difficulty: Literal["easy", "medium", "hard"] | None = None
    safety_tags: tuple[Identifier, ...] = ()

    @model_validator(mode="after")
    def require_scoring_reference(self) -> "EvaluationCase":
        if self.reference is None and not self.predicates:
            raise ValueError("A reference or predicates are required")
        return self

    @computed_field
    @property
    def input_hash(self) -> str:
        return content_hash([item.model_dump() for item in self.messages])


class DatasetVersion(EvaluationModel):
    dataset_id: Identifier
    version: Identifier
    kind: Literal["development", "held_out"]
    owner_id: Identifier
    source_ref: str = Field(min_length=1, max_length=200)
    license_ref: str = Field(min_length=1, max_length=200)
    cases: tuple[EvaluationCase, ...] = Field(min_length=1, max_length=1000)
    status: Literal["draft", "published", "retired"] = "draft"
    published_at: AwareDatetime | None = None
    created_at: AwareDatetime = Field(default_factory=lambda: datetime.now(UTC))

    @model_validator(mode="after")
    def require_distinct_cases(self) -> "DatasetVersion":
        if len({case.case_id for case in self.cases}) != len(self.cases):
            raise ValueError("Case IDs must be unique in a version")
        return self

    @computed_field
    @property
    def content_hash(self) -> str:
        fields = self.model_dump(mode="json", exclude_computed_fields=True,
                                 exclude={"status", "published_at", "created_at"})
        return content_hash(fields)


class ModelBinding(EvaluationModel):
    model_id: Identifier
    revision: Identifier
    configuration_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


def _reject_secret_fields(value: object) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if any(part in key.lower() for part in ("secret", "credential", "api_key", "password", "authorization")):
                raise ValueError("Credentials are not allowed in evaluation snapshots")
            _reject_secret_fields(child)
    elif isinstance(value, list):
        for child in value:
            _reject_secret_fields(child)


class ConfigurationSnapshot(EvaluationModel):
    scope: tuple[Identifier, ...] = Field(min_length=1)
    model_revisions: tuple[ModelBinding, ...] = Field(min_length=1)
    effective_config: str

    @field_validator("effective_config", mode="before")
    @classmethod
    def freeze_config(cls, value: object) -> str:
        decoded = json.loads(value) if isinstance(value, str) else value
        if not isinstance(decoded, dict):
            raise ValueError("Effective config must be an object")
        _reject_secret_fields(decoded)
        return canonical_json(decoded)

    @model_validator(mode="after")
    def unique_models(self) -> "ConfigurationSnapshot":
        if len({item.model_id for item in self.model_revisions}) != len(self.model_revisions):
            raise ValueError("Model bindings must be unique")
        return self

    @computed_field
    @property
    def snapshot_hash(self) -> str:
        return content_hash(self)


class CandidateSnapshot(ConfigurationSnapshot):
    policy_id: Identifier
    policy_version: Identifier


class BaselineSnapshot(ConfigurationSnapshot):
    baseline_model_id: Identifier

    @model_validator(mode="after")
    def baseline_is_bound(self) -> "BaselineSnapshot":
        if self.baseline_model_id not in {model.model_id for model in self.model_revisions}:
            raise ValueError("Baseline model must have a revision binding")
        return self


class RubricDimension(EvaluationModel):
    name: Identifier
    minimum: float = Field(allow_inf_nan=False)
    maximum: float = Field(allow_inf_nan=False)
    weight: Decimal = Field(gt=0, allow_inf_nan=False)
    normalization: Literal["linear"]

    @model_validator(mode="after")
    def valid_scale(self) -> "RubricDimension":
        if self.maximum <= self.minimum:
            raise ValueError("Dimension maximum must exceed minimum")
        return self


class RubricVersion(EvaluationModel):
    version: Identifier
    status: Literal["draft", "approved", "retired"] = "draft"
    scorer_type: Literal["rule", "judge"]
    scorer_version: Identifier
    calibration_ref: Identifier | None = None
    approved_at: AwareDatetime | None = None
    approved_by: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    dimensions: tuple[RubricDimension, ...] = Field(min_length=1)

    @computed_field
    @property
    def content_hash(self) -> str:
        return content_hash(self.model_dump(mode="python", exclude={"approved_by"}, exclude_computed_fields=True))


class CriterionCheck(EvaluationModel):
    metric: Literal["quality_score", "quality_delta", "total_cost_usd", "p95_latency_ms",
                    "success_rate", "safety_violations"]
    comparator: Literal["ge", "le", "eq"]
    threshold: Decimal = Field(allow_inf_nan=False)


class RegressionCriteria(EvaluationModel):
    version: Identifier
    status: Literal["draft", "approved", "retired"] = "draft"
    approved_at: AwareDatetime | None = None
    approved_by: Identifier | None = Field(default=None, exclude_if=lambda value: value is None)
    min_samples: int = Field(gt=0, strict=True)
    ttl_seconds: int = Field(gt=0, strict=True)
    required_checks: tuple[CriterionCheck, ...]

    @model_validator(mode="after")
    def require_metrics(self) -> "RegressionCriteria":
        names = [check.metric for check in self.required_checks]
        if set(names) != {"quality_score", "quality_delta", "total_cost_usd", "p95_latency_ms",
                          "success_rate", "safety_violations"} or len(names) != 6:
            raise ValueError("Criteria must define each required metric exactly once")
        if self.status == "approved" and self.approved_at is None:
            raise ValueError("Approved criteria require an approval timestamp")
        return self

    @computed_field
    @property
    def content_hash(self) -> str:
        return content_hash(self.model_dump(mode="python", exclude={"approved_by"}, exclude_computed_fields=True))


Strategy = Literal["fixed_model", "intelligent_router"]
STRATEGIES: tuple[Strategy, Strategy] = ("fixed_model", "intelligent_router")
PositiveInt = Annotated[int, Field(strict=True, gt=0)]
Count = Annotated[int, Field(strict=True, ge=0)]


class RunRequest(EvaluationModel):
    kind: Literal["benchmark", "regression"]
    dataset_id: Identifier
    dataset_version: Identifier
    strategies: tuple[Strategy, ...] = STRATEGIES
    baseline_model_id: Identifier
    policy_id: Identifier = "policy_001"
    policy_version: Identifier
    rubric_version: Identifier
    criteria_version: Identifier | None = None
    execution_profile: Identifier
    repetitions: PositiveInt = 1

    @field_validator("strategies")
    @classmethod
    def paired_strategies(cls, value: tuple) -> tuple:
        if len(value) != 2 or set(value) != set(STRATEGIES):
            raise ValueError("Both strategies are required exactly once")
        return STRATEGIES


class ExecutionSettings(EvaluationModel):
    temperature: float = Field(default=0, ge=0, le=2, allow_inf_nan=False)
    max_output_tokens: PositiveInt = 512
    timeout_ms: PositiveInt = 30_000


class Coverage(EvaluationModel):
    available: Count
    expected: Count

    @model_validator(mode="after")
    def valid_coverage(self) -> "Coverage":
        if self.available > self.expected:
            raise ValueError("Available cannot exceed expected")
        return self


class Measurement(EvaluationModel):
    value: Usd | None
    source: Identifier
    unit: Literal["usd", "ms", "ratio"] = "usd"
    reason: Literal["NO_RESPONSE", "SCORER_ERROR", "INCOMPLETE_BILLING", "NOT_MEASURED", "UNRESOLVED_DISPATCH"] | None = None

    @model_validator(mode="after")
    def missing_reason(self) -> "Measurement":
        if (self.value is None) != (self.reason is not None):
            raise ValueError("Missing measurement requires a reason; measured value has none")
        return self


class QualityMeasurement(Measurement):
    value: Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)] | None
    unit: Literal["ratio"] = "ratio"


class DimensionScore(EvaluationModel):
    name: Identifier
    value: float = Field(allow_inf_nan=False)


class JudgeAssessment(EvaluationModel):
    # Tuple storage keeps nested assessment immutable, accepting JSON objects at the boundary.
    scores: tuple[DimensionScore, ...]
    judge_revision: Identifier
    calibration_ref: Identifier

    @field_validator("scores", mode="before")
    @classmethod
    def parse_scores(cls, value: object) -> object:
        if isinstance(value, dict):
            return [{"name": key, "value": score} for key, score in value.items()]
        return value


class ExecutionRequest(EvaluationModel):
    request_id: Identifier
    run_id: Identifier
    case_id: Identifier
    application_id: Identifier
    messages: tuple[Message, ...]
    input_hash: str
    strategy: Strategy
    repetition: PositiveInt
    snapshot: BaselineSnapshot | CandidateSnapshot
    settings: ExecutionSettings
    rubric_hash: str


ExecutionErrorCode = Literal[
    "PROVIDER_ERROR", "GATEWAY_TIMEOUT", "CANCELLED", "UNRESOLVED_DISPATCH", "INVALID_EXECUTION",
    "EGRESS_DENIED", "NOT_DISPATCHED", "EXECUTION_ERROR",
]


class RoutingMeasurement(EvaluationModel):
    task_type: Identifier | None = None
    difficulty: Difficulty | None = None
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    difficulty_source: DifficultySource
    classifier_status: Literal["ok", "low_confidence", "error", "skipped"] | None = None
    classifier_error_code: ClassifierErrorCode | None = None
    classifier_predicted_difficulty: Difficulty | None = None
    selected_model: Identifier | None = None


class ExecutionOutcome(EvaluationModel):
    outcome: Literal["success", "error", "timeout", "cancelled"]
    response: str | None = None
    actual_model: Identifier | None = None
    attempts: tuple[RequestAttempt, ...] = ()
    auxiliary_calls: tuple[RequestAttempt, ...] = ()
    billing_complete: bool = False
    latency_ms: Count | None = None
    latency_source: Literal["fixture", "gateway", "imported"] = "fixture"
    safety_violations: Count | None = None
    safety_source: Identifier | None = None
    safe_error_code: ExecutionErrorCode | None = None
    routing: RoutingMeasurement | None = None


class CaseResult(EvaluationModel):
    run_id: Identifier
    case_id: Identifier
    application_id: Identifier
    strategy: Strategy
    repetition: PositiveInt
    request_id: Identifier
    input_hash: str
    rubric_version: Identifier
    rubric_hash: str
    scorer_version: Identifier
    outcome: Literal["success", "error", "timeout", "cancelled"]
    actual_model: Identifier | None
    actual_model_revision: Identifier | None
    response: str | None
    attempts: tuple[RequestAttempt, ...]
    auxiliary_calls: tuple[RequestAttempt, ...]
    quality: QualityMeasurement
    cost: Measurement
    latency: Measurement
    cost_calls: Coverage
    price_snapshot_hash: str
    judge_cost_usd: Usd | None = None
    safety_violations: Count | None = None
    safety_source: Identifier | None = None
    safe_error_code: ExecutionErrorCode | None = None
    routing: RoutingMeasurement | None = None

    @property
    def key(self) -> tuple[str, str, str, int]:
        return self.run_id, self.case_id, self.strategy, self.repetition


class SummaryCoverage(EvaluationModel):
    quality: Coverage
    cost: Coverage
    latency: Coverage
    cost_calls: Coverage


class MetricSource(EvaluationModel):
    execution: Literal["fixture", "live", "imported_benchmark"]
    quality: Identifier
    latency: Identifier


class ModelCount(EvaluationModel):
    model_id: Identifier
    count: Count


class DifficultyModelCount(ModelCount):
    difficulty: Difficulty


class StrategySummary(EvaluationModel):
    strategy: Strategy
    quality_score: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    total_cost_usd: Usd | None
    average_latency_ms: float | None = Field(ge=0, allow_inf_nan=False)
    p50_latency_ms: Count | None
    p95_latency_ms: Count | None
    success_rate: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    total_cases: Count
    successful_cases: Count
    failed_cases: Count
    routing_distribution: tuple[ModelCount, ...]
    source: MetricSource
    coverage: SummaryCoverage
    zero_score_cases: Count | None = None
    execution_errors: dict[ExecutionErrorCode, Count] | None = None
    judge_cost_usd: Usd | None = None
    routing_distribution_by_difficulty: tuple[DifficultyModelCount, ...] | None = None


GateStatus = Literal["pass", "fail", "insufficient_data"]
GateMetric = Literal["quality_score", "quality_delta", "total_cost_usd", "p95_latency_ms", "success_rate", "safety_violations"]
GateReason = Literal[
    "EVIDENCE_MISSING", "RUN_NOT_COMPLETED", "NOT_REGRESSION", "UNAPPROVED_CRITERIA",
    "SNAPSHOT_MISMATCH", "SCOPE_MISMATCH", "DATASET_MISMATCH", "BASELINE_MISMATCH",
    "SCORER_MISMATCH", "GATE_FAILED", "INSUFFICIENT_DATA", "EVIDENCE_EXPIRED",
    "EVIDENCE_REVOKED", "NON_PRODUCTION_SOURCE",
]
CheckReason = Literal["MISSING_METRIC", "INSUFFICIENT_SAMPLES", "INCOMPATIBLE_SOURCE"]
Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class GateSelector(EvaluationModel):
    task_type: Identifier | None = None


class GateCheck(EvaluationModel):
    metric: GateMetric
    selector: GateSelector = Field(default_factory=GateSelector)
    comparator: Literal["ge", "le", "eq"]
    threshold: Decimal = Field(allow_inf_nan=False)
    value: Decimal | None = Field(allow_inf_nan=False)
    unit: Literal["score_0_1", "score_delta", "usd", "ms", "ratio", "count"]
    source: Identifier
    available: Count
    expected: Count
    required: Literal[True] = True
    status: GateStatus
    reason_code: CheckReason | None = None

    @model_validator(mode="after")
    def consistent_check(self) -> "GateCheck":
        if self.available > self.expected:
            raise ValueError("Invalid check coverage")
        matches = self.value is not None and (
            self.value >= self.threshold if self.comparator == "ge" else
            self.value <= self.threshold if self.comparator == "le" else self.value == self.threshold
        )
        if self.status == "pass" and (not matches or self.available != self.expected or self.expected == 0 or self.reason_code):
            raise ValueError("A passing check requires complete valid data")
        if self.status == "fail" and (self.value is None or matches):
            raise ValueError("A failing check requires a measured violation")
        if self.status == "insufficient_data" and self.reason_code is None:
            raise ValueError("An incomplete check requires a reason")
        return self


class GateEvaluation(EvaluationModel):
    status: GateStatus
    checks: tuple[GateCheck, ...]
    reason_codes: tuple[GateReason, ...] = ()

    @model_validator(mode="after")
    def consistent_status(self) -> "GateEvaluation":
        names = {check.metric for check in self.checks}
        if len(names) != len(self.checks):
            raise ValueError("Duplicate gate checks")
        if self.status == "pass" and (len(names) != 6 or self.reason_codes or any(check.status != "pass" for check in self.checks)):
            raise ValueError("PASS requires every required check")
        if self.status == "fail" and not any(check.status == "fail" for check in self.checks):
            raise ValueError("FAIL requires a measured violation")
        return self


class GateBinding(EvaluationModel):
    policy_id: Identifier
    policy_version: Identifier
    candidate_snapshot_hash: Hash
    scope: tuple[Identifier, ...] = Field(min_length=1)
    baseline_model_id: Identifier
    baseline_model_revision: Identifier
    baseline_snapshot_hash: Hash
    execution_settings_hash: Hash
    dataset_id: Identifier
    dataset_version: Identifier
    dataset_content_hash: Hash
    dataset_split: Literal["development", "held_out"]
    rubric_version: Identifier
    rubric_hash: Hash
    scorer_version: Identifier
    scorer_type: Literal["rule", "judge"]
    calibration_ref: Identifier | None
    criteria_version: Identifier | None
    criteria_hash: Hash | None
    criteria_approved_at: AwareDatetime | None

    @field_validator("scope")
    @classmethod
    def canonical_scope(cls, value: tuple) -> tuple:
        if len(set(value)) != len(value):
            raise ValueError("Scope must be unique")
        return tuple(sorted(value))


class ParetoReference(EvaluationModel):
    report_id: Identifier
    strategy: Strategy


ParetoExclusion = Literal["INCOMPATIBLE_BENCHMARK", "MISSING_METRIC", "INCOMPLETE_COVERAGE", "EXECUTION_ERROR"]


class ParetoPoint(ParetoReference):
    run_id: Identifier
    snapshot_hash: str
    configuration: Identifier
    completed_at: AwareDatetime
    summary: StrategySummary
    status: Literal["frontier", "dominated", "excluded"]
    exclusions: tuple[ParetoExclusion, ...] = ()
    dominated_by: ParetoReference | None = None


class ParetoComparison(EvaluationModel):
    report_id: Identifier
    application_ids: tuple[Identifier, ...]
    points: tuple[ParetoPoint, ...]


class GateEvidence(EvaluationModel):
    schema_version: Literal["1"] = "1"
    evidence_id: Identifier
    evaluation_run_id: Identifier
    report_id: Identifier
    kind: Literal["regression"] = "regression"
    run_status: Literal["completed"] = "completed"
    binding: GateBinding
    execution_mode: Literal["fixture", "live", "imported_benchmark"]
    eligible_for_production: bool = False
    regression: GateEvaluation
    started_at: AwareDatetime
    completed_at: AwareDatetime
    valid_until: AwareDatetime | None
    revoked_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def consistent_evidence(self) -> "GateEvidence":
        if self.completed_at < self.started_at or (self.valid_until is not None and self.valid_until <= self.completed_at):
            raise ValueError("Invalid evidence lifetime")
        if self.revoked_at is not None and self.revoked_at < self.completed_at:
            raise ValueError("Revocation cannot predate completion")
        if self.eligible_for_production and (
            self.execution_mode != "live" or self.regression.status != "pass" or self.valid_until is None
            or self.binding.dataset_split != "held_out" or self.binding.criteria_hash is None
            or self.binding.criteria_approved_at is None or self.binding.criteria_approved_at >= self.started_at
            or (self.binding.scorer_type == "judge" and self.binding.calibration_ref is None)
        ):
            raise ValueError("Evidence lacks production provenance")
        return self


class CalibrationApproval(EvaluationModel):
    reference: Identifier
    scorer_version: Identifier
    approved_at: AwareDatetime


class Report(EvaluationModel):
    report_id: Identifier
    run_id: Identifier
    kind: Literal["benchmark", "regression"]
    status: Literal["completed"] = "completed"
    dataset_id: Identifier
    dataset_version: Identifier
    dataset_hash: str
    baseline_snapshot_hash: str
    candidate_snapshot_hash: str
    rubric_hash: str
    price_snapshot_hash: str
    baseline: BaselineSnapshot
    candidate: CandidateSnapshot
    rubric: RubricVersion
    criteria: RegressionCriteria | None = None
    execution_settings: ExecutionSettings
    execution_profile: Identifier
    price_snapshot: tuple[ModelPrice, ...]
    scope: tuple[Identifier, ...]
    policy_id: Identifier
    policy_version: Identifier
    rubric_version: Identifier
    criteria_version: Identifier | None
    completed_at: AwareDatetime
    valid_until: AwareDatetime | None = None
    execution_mode: Literal["fixture", "live", "imported_benchmark"]
    eligible_for_production: bool = False
    results: tuple[StrategySummary, ...]
    quality_delta: float | None = Field(ge=-1, le=1, allow_inf_nan=False)
    paired_quality: Coverage
    regression: GateEvaluation | None = None
    evidence_id: Identifier | None = None

    @field_validator("results")
    @classmethod
    def require_both_strategies(cls, value: tuple) -> tuple:
        if len(value) != 2 or {v.strategy for v in value} != set(STRATEGIES):
            raise ValueError("Report requires exactly two strategy summaries")
        return value


class Run(EvaluationModel):
    run_id: Identifier
    actor_id: Identifier
    request: RunRequest
    status: Literal["pending", "running", "completed", "failed"] = "pending"
    execution_mode: Literal["fixture", "live", "imported_benchmark"]
    production_approved: bool = False
    scope: tuple[Identifier, ...]
    dataset: DatasetVersion
    baseline: BaselineSnapshot
    candidate: CandidateSnapshot
    rubric: RubricVersion
    criteria: RegressionCriteria | None = None
    settings: ExecutionSettings
    prices: tuple[ModelPrice, ...]
    created_at: AwareDatetime
    started_at: AwareDatetime | None = None
    completed_at: AwareDatetime | None = None
    report: Report | None = None
    safe_error_code: Literal["INVALID_RESULTS"] | None = None

    @property
    def expected_pairs(self) -> int:
        return len(self.dataset.cases) * self.request.repetitions


class ReportGrant(EvaluationModel):
    grant_id: Identifier
    report_id: Identifier
    application_id: Identifier
    shared_at: AwareDatetime
    shared_by: Identifier
    revoked_at: AwareDatetime | None = None


class ReportFilters(EvaluationModel):
    task_type: Identifier | None = None
    difficulty: Literal["easy", "medium", "hard"] | None = None
    model_id: Identifier | None = None
    outcome: Literal["success", "error", "timeout", "cancelled"] | None = None
    strategy: Strategy | None = None


class CaseReference(EvaluationModel):
    case_id: Identifier
    strategy: Strategy
    repetition: PositiveInt
    request_id: Identifier


class ReportGroup(EvaluationModel):
    group_by: Literal["task_type", "difficulty", "actual_model"]
    value: str | None
    strategy: Strategy
    response_metrics: StrategySummary
    attempt_cost_usd: Usd | None
    attempt_cost_coverage: Coverage
    case_refs: tuple[CaseReference, ...]


class ReportInsight(EvaluationModel):
    kind: Literal["highest_measured_cost", "highest_measured_latency", "lowest_measured_quality"]
    group_value: str | None
    strategy: Strategy
    value: Decimal = Field(allow_inf_nan=False)
    coverage: Coverage
    case_refs: tuple[CaseReference, ...] = Field(min_length=1)


class ReportProjection(EvaluationModel):
    report_id: Identifier
    run_id: Identifier
    kind: Literal["benchmark", "regression"]
    completed_at: AwareDatetime
    application_ids: tuple[Identifier, ...]
    is_app_projection: bool
    dataset_id: Identifier
    dataset_version: Identifier
    rubric_version: Identifier
    rubric_hash: Hash
    filters: ReportFilters
    results: tuple[StrategySummary, ...]
    groups: tuple[ReportGroup, ...]
    insights: tuple[ReportInsight, ...]
    quality_delta: float | None = Field(ge=-1, le=1, allow_inf_nan=False)
    paired_quality: Coverage


class QualityPublicationRequest(EvaluationModel):
    application_id: Identifier
    model_id: Identifier
    strategy: Strategy
    rubric_version: Identifier
    publication_policy_version: Identifier


class QualityPublicationPolicy(EvaluationModel):
    version: Identifier
    status: Literal["draft", "approved", "retired"] = "approved"
    strategy: Strategy
    rubric_version: Identifier
    rubric_hash: Hash
    allowed_execution_modes: tuple[Literal["fixture", "live", "imported_benchmark"], ...] = ("fixture",)
    minimum_coverage: Decimal = Field(default=Decimal(1), ge=0, le=1, allow_inf_nan=False)
    min_samples: PositiveInt = 1
    ttl_seconds: PositiveInt = 3600
    selection: Literal["latest_completed"] = "latest_completed"
    score_scale: Literal["0_1"] = "0_1"

    @computed_field
    @property
    def content_hash(self) -> str:
        return content_hash(self)


class QualityModelBinding(EvaluationModel):
    application_id: Identifier
    model_id: Identifier
    revision: Identifier
    configuration_hash: Hash


class QualityObservation(EvaluationModel):
    observation_id: Identifier
    source: Identifier
    report_id: Identifier
    run_id: Identifier
    application_id: Identifier
    grant_id: Identifier
    model_id: Identifier
    model_revision: Identifier
    model_configuration_hash: Hash
    strategy: Strategy
    rubric_version: Identifier
    rubric_hash: Hash
    scorer_version: Identifier
    calibration_ref: Identifier | None = None
    dataset_id: Identifier
    dataset_version: Identifier
    dataset_hash: Hash
    dataset_split: Literal["development"]
    run_status: Literal["completed"] = "completed"
    score: Annotated[Decimal, Field(ge=0, le=1, allow_inf_nan=False)] | None
    score_scale: Literal["0_1"] = "0_1"
    coverage: Coverage
    source_type: Literal["fixture", "live", "imported_benchmark"]
    evaluated_at: AwareDatetime
    published_at: AwareDatetime
    valid_until: AwareDatetime
    published_by: Identifier
    publication_policy_version: Identifier
    publication_policy_hash: Hash

    @model_validator(mode="after")
    def consistent_observation(self) -> "QualityObservation":
        if self.source != self.observation_id:
            raise ValueError("Source must identify this observation")
        if self.coverage.expected == 0 or (self.score is None) != (self.coverage.available == 0):
            raise ValueError("Quality score and coverage must agree")
        if not self.evaluated_at <= self.published_at < self.valid_until:
            raise ValueError("Invalid quality lifetime")
        return self

    @property
    def publication_key(self) -> tuple:
        return (self.report_id, self.application_id, self.strategy, self.model_id, self.model_revision,
                self.model_configuration_hash, self.rubric_hash, self.publication_policy_version, self.grant_id)
