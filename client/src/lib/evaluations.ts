import { apiBase } from "./api";
import { tr } from "./i18n";

/** Decimal values remain strings so zero, missing values and currency retain their meaning. */
export type DecimalString = string;
export type EvaluationStrategy = "fixed_model" | "intelligent_router";
export type EvaluationKind = "benchmark" | "regression";
export type ExecutionMode = "fixture" | "live" | "imported_benchmark";
export type GateStatus = "pass" | "fail" | "insufficient_data";
export type CaseOutcome = "success" | "error" | "timeout" | "cancelled";
export type Coverage = { available: number; expected: number };
export type Difficulty = "easy" | "medium" | "hard";
export type Message = { role: "system" | "user" | "assistant"; content: string };
export type Predicate = { kind: "exact" | "contains" | "not_contains" | "contains_any" | "refusal"; value: string };
export type EvaluationCaseInput = {
  case_id: string; lineage_group: string; application_id: string; messages: readonly Message[];
  reference?: string | null; predicates?: readonly Predicate[]; task_type?: string | null;
  difficulty?: Difficulty | null; safety_tags?: readonly string[];
};
export type DatasetInput = {
  dataset_id: string; version: string; kind: "development" | "held_out"; owner_id: string;
  source_ref: string; license_ref: string; cases: readonly EvaluationCaseInput[];
};
export type DatasetMetadata = Omit<DatasetInput, "cases"> & {
  status: "draft" | "published" | "retired"; published_at: string | null; created_at: string;
  content_hash: string; case_count: number;
};
export type Page<T> = { items: T[]; next_cursor: string | null };
export type ExecutionSettings = { temperature: number; max_output_tokens: number; timeout_ms: number };
export type EvaluationRunInput = {
  kind: EvaluationKind; dataset_id: string; dataset_version: string;
  strategies?: readonly [EvaluationStrategy, EvaluationStrategy]; baseline_model_id: string;
  policy_id?: string; policy_version: string; rubric_version: string; criteria_version?: string | null;
  execution_profile: string; repetitions?: number;
};
export type ModelBinding = { model_id: string; revision: string; configuration_hash: string | null };
type ConfigurationSnapshot = {
  scope: string[]; model_revisions: ModelBinding[]; effective_config: string; snapshot_hash: string;
};
export type BaselineSnapshot = ConfigurationSnapshot & { baseline_model_id: string };
export type CandidateSnapshot = ConfigurationSnapshot & { policy_id: string; policy_version: string };
export type RubricDimension = { name: string; minimum: number; maximum: number; weight: DecimalString; normalization: "linear" };
export type RubricVersion = {
  version: string; status: "draft" | "approved" | "retired"; scorer_type: "rule" | "judge";
  scorer_version: string; calibration_ref: string | null; approved_at: string | null;
  dimensions: RubricDimension[]; content_hash: string;
};
export type GateMetric = "quality_score" | "quality_delta" | "total_cost_usd" | "p95_latency_ms" | "success_rate" | "safety_violations";
export type CriterionCheck = { metric: GateMetric; comparator: "ge" | "le" | "eq"; threshold: DecimalString };
export type RegressionCriteria = {
  version: string; status: "draft" | "approved" | "retired"; approved_at: string | null;
  min_samples: number; ttl_seconds: number; required_checks: CriterionCheck[]; content_hash: string;
};
export type GateCheck = CriterionCheck & {
  selector: { task_type: string | null }; value: DecimalString | null;
  unit: "score_0_1" | "score_delta" | "usd" | "ms" | "ratio" | "count";
  source: string; available: number; expected: number; required: true; status: GateStatus;
  reason_code: "MISSING_METRIC" | "INSUFFICIENT_SAMPLES" | "INCOMPATIBLE_SOURCE" | null;
};
export type GateReason = "EVIDENCE_MISSING" | "RUN_NOT_COMPLETED" | "NOT_REGRESSION" | "UNAPPROVED_CRITERIA"
  | "SNAPSHOT_MISMATCH" | "SCOPE_MISMATCH" | "DATASET_MISMATCH" | "BASELINE_MISMATCH" | "SCORER_MISMATCH"
  | "GATE_FAILED" | "INSUFFICIENT_DATA" | "EVIDENCE_EXPIRED" | "EVIDENCE_REVOKED" | "NON_PRODUCTION_SOURCE";
export type GateEvaluation = { status: GateStatus; checks: GateCheck[]; reason_codes: GateReason[] };
export type GateBinding = {
  policy_id: string; policy_version: string; candidate_snapshot_hash: string; scope: string[];
  baseline_model_id: string; baseline_model_revision: string; baseline_snapshot_hash: string;
  execution_settings_hash: string; dataset_id: string; dataset_version: string; dataset_content_hash: string;
  dataset_split: "development" | "held_out"; rubric_version: string; rubric_hash: string;
  scorer_version: string; scorer_type: "rule" | "judge"; calibration_ref: string | null;
  criteria_version: string | null; criteria_hash: string | null; criteria_approved_at: string | null;
};
export type GateEvidence = {
  schema_version: "1"; evidence_id: string; evaluation_run_id: string; report_id: string;
  kind: "regression"; run_status: "completed"; binding: GateBinding; execution_mode: ExecutionMode;
  eligible_for_production: boolean; regression: GateEvaluation; started_at: string; completed_at: string;
  valid_until: string | null; revoked_at: string | null;
};
export type StrategySummary = {
  strategy: EvaluationStrategy; quality_score: number | null; total_cost_usd: DecimalString | null;
  average_latency_ms: number | null; p50_latency_ms: number | null; p95_latency_ms: number | null;
  success_rate: number | null; total_cases: number; successful_cases: number; failed_cases: number;
  zero_score_cases?: number | null;
  execution_errors?: Record<string, number> | null;
  routing_distribution_by_difficulty?: { difficulty: "easy" | "medium" | "hard"; model_id: string; count: number }[] | null;
  routing_distribution: { model_id: string; count: number }[];
  source: { execution: ExecutionMode; quality: string; latency: string };
  coverage: { quality: Coverage; cost: Coverage; latency: Coverage; cost_calls: Coverage };
  judge_cost_usd: DecimalString | null;
};
export type CaseReference = { case_id: string; strategy: EvaluationStrategy; repetition: number; request_id: string };
export type ParetoExclusion = "INCOMPATIBLE_BENCHMARK" | "MISSING_METRIC" | "INCOMPLETE_COVERAGE" | "EXECUTION_ERROR";
export type ParetoPoint = {
  report_id: string; run_id: string; strategy: EvaluationStrategy; configuration: string; snapshot_hash: string;
  completed_at: string; summary: StrategySummary; status: "frontier" | "dominated" | "excluded";
  exclusions: ParetoExclusion[]; dominated_by: { report_id: string; strategy: EvaluationStrategy } | null;
};
export type ParetoComparison = { report_id: string; application_ids: string[]; points: ParetoPoint[] };
export type ReportFilters = {
  task_type?: string; difficulty?: Difficulty; model_id?: string; outcome?: CaseOutcome; strategy?: EvaluationStrategy;
};
type AppliedFilters = { [K in keyof Required<ReportFilters>]: Required<ReportFilters>[K] | null };
export type ReportQuery = ReportFilters & {
  group_by?: "task_type" | "difficulty" | "actual_model"; limit?: number; cursor?: string;
};
export type ReportGroup = {
  group_by: "task_type" | "difficulty" | "actual_model"; value: string | null; strategy: EvaluationStrategy;
  response_metrics: StrategySummary; attempt_cost_usd: DecimalString | null;
  attempt_cost_coverage: Coverage; case_refs: CaseReference[];
};
export type ReportInsight = {
  kind: "highest_measured_cost" | "highest_measured_latency" | "lowest_measured_quality";
  group_value: string | null; strategy: EvaluationStrategy; value: DecimalString;
  coverage: Coverage; case_refs: CaseReference[];
};
export type ReportProjection = {
  report_id: string; run_id: string; kind: EvaluationKind; completed_at: string; application_ids: string[];
  is_app_projection: boolean; dataset_id: string; dataset_version: string; rubric_version: string; rubric_hash: string;
  filters: AppliedFilters; results: StrategySummary[]; groups: ReportGroup[]; insights: ReportInsight[];
  quality_delta: number | null; paired_quality: Coverage;
};
export type ModelPrice = {
  id: number | null; model_id: string; effective_from: string; effective_to: string | null;
  input_usd_per_million: DecimalString; output_usd_per_million: DecimalString;
};
export type EvaluationReport = {
  report_id: string; run_id: string; kind: EvaluationKind; status: "completed";
  dataset_id: string; dataset_version: string; dataset_hash: string; baseline_snapshot_hash: string;
  candidate_snapshot_hash: string; rubric_hash: string; price_snapshot_hash: string;
  baseline: BaselineSnapshot; candidate: CandidateSnapshot; rubric: RubricVersion; criteria: RegressionCriteria | null;
  execution_settings: ExecutionSettings; execution_profile: string; price_snapshot: ModelPrice[]; scope: string[];
  policy_id: string; policy_version: string; rubric_version: string; criteria_version: string | null;
  completed_at: string; valid_until: string | null; execution_mode: ExecutionMode; eligible_for_production: boolean;
  results: StrategySummary[]; quality_delta: number | null; paired_quality: Coverage;
  regression: GateEvaluation | null; evidence_id: string | null;
};
type RunCommon = {
  run_id: string; execution_mode: ExecutionMode;
  bindings: { dataset_id: string; dataset_version: string; dataset_hash: string; baseline_snapshot_hash: string;
    candidate_snapshot_hash: string; rubric_hash: string; execution_settings: ExecutionSettings; scope: string[] };
  progress: { completed_pairs: number; expected_pairs: number };
  /** Server cho phép chạy tiếp lúc này: run failed do lỗi hạ tầng, hoặc không còn worker giữ claim. */
  resumable: boolean;
};
export type EvaluationRunView = RunCommon & (
  | { status: "pending" | "running"; safe_error_code: null; report: null; regression: null; evidence: null; analysis: null }
  | { status: "failed"; safe_error_code: "INVALID_RESULTS"; report: null; regression: null; evidence: null; analysis: null }
  | { status: "completed"; safe_error_code: null; report: EvaluationReport; regression: GateEvaluation | null; evidence: GateEvidence | null; analysis: ReportProjection }
);
/** An idempotent POST retry can return an already completed or failed run. */
export type RunAccepted = { run_id: string; status: "pending" | "running" | "completed" | "failed" };
export type Measurement = { value: DecimalString | null; source: string; unit: "usd" | "ms" | "ratio"; reason: string | null };
export type RequestAttempt = {
  model_id: string; attempt_number: number; dispatched_at: string; status: CaseOutcome;
  latency_ms: number | null; usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number } | null;
  estimated_cost_usd: DecimalString | null; error_code: string | null; model_price_id: number | null;
};
export type EvaluationCaseView = CaseReference & {
  run_id: string; application_id: string; rubric_version: string; rubric_hash: string; scorer_version: string;
  outcome: CaseOutcome; actual_model: string | null; actual_model_revision: string | null;
  input_hash?: string; response?: string | null; attempts: RequestAttempt[]; auxiliary_calls: RequestAttempt[];
  quality: Measurement; cost: Measurement; latency: Measurement; cost_calls: Coverage; price_snapshot_hash: string;
  judge_cost_usd: DecimalString | null; safety_violations: number | null; safety_source: string | null;
  safe_error_code: string | null; task_type: string | null; difficulty: Difficulty | null;
  routing?: {
    task_type: string | null; difficulty: Difficulty | null; confidence: number | null;
    difficulty_source: "llm" | "llm_low_confidence" | "rubric" | "policy_uncertain" | "explicit";
    classifier_status: "ok" | "low_confidence" | "error" | "skipped" | null;
    classifier_error_code: "CLASSIFIER_TIMEOUT" | "CLASSIFIER_INVALID_SCHEMA" | "CLASSIFIER_PROVIDER_ERROR" | null;
    classifier_predicted_difficulty: Difficulty | null; selected_model: string | null;
  } | null;
};
export type EvaluationExport = { report: ReportProjection; cases: EvaluationCaseView[] };
export type ReportGrant = { grant_id: string; report_id: string; application_id: string; shared_at: string; shared_by: string; revoked_at: string | null };
export type QualityPublicationInput = { application_id: string; model_id: string; strategy: EvaluationStrategy; rubric_version: string; publication_policy_version: string };
export type QualityObservation = {
  observation_id: string; source: string; report_id: string; run_id: string; application_id: string; grant_id: string;
  model_id: string; model_revision: string; model_configuration_hash: string; strategy: EvaluationStrategy;
  rubric_version: string; rubric_hash: string; scorer_version: string; calibration_ref: string | null;
  dataset_id: string; dataset_version: string; dataset_hash: string; dataset_split: "development"; run_status: "completed";
  score: DecimalString | null; score_scale: "0_1"; coverage: Coverage; source_type: ExecutionMode;
  evaluated_at: string; published_at: string; valid_until: string; published_by: string;
  publication_policy_version: string; publication_policy_hash: string;
};

/** Quá khoảng này mà trạng thái và số cặp không đổi thì trang ngừng tự hỏi lại. */
export const STALL_AFTER_MS = 10 * 60_000;
export type ProgressMark = { signature: string; since: number };

/** Giữ mốc cũ khi chưa có tiến độ mới; đổi trạng thái hoặc số cặp hoàn tất thì tính lại từ `now`. */
export function markProgress(previous: ProgressMark | undefined, view: Pick<EvaluationRunView, "status" | "progress">, now: number): ProgressMark {
  const signature = `${view.status}:${view.progress.completed_pairs}`;
  return previous?.signature === signature ? previous : { signature, since: now };
}
export const isStalled = (mark: ProgressMark, now: number) => now - mark.since >= STALL_AFTER_MS;

export class EvaluationHttpError extends Error {
  constructor(readonly status: number, readonly code?: string, readonly requestId?: string, reason?: "APP_EGRESS_DENIED") {
    super(status === 404 ? tr("Không tìm thấy báo cáo hoặc bạn chưa được chia sẻ quyền xem.", "Report not found, or it has not been shared with you.")
      : status === 401 ? tr("Vui lòng đăng nhập để tiếp tục.", "Please sign in to continue.")
      : status === 403 ? tr("Bạn không có quyền thực hiện thao tác này.", "You do not have permission to do this.")
      : status === 409 ? tr("Dữ liệu hoặc phiên bản đã thay đổi. Hãy kiểm tra lại lượt chạy.", "The data or version has changed. Check the run again.")
      : status === 400 && code === "INVALID_EVALUATION" ? (reason === "APP_EGRESS_DENIED"
        ? tr("Ứng dụng dùng cho lượt đánh giá chưa được phép gọi nhà cung cấp. Hãy chọn policy và dataset thuộc ứng dụng được cấp quyền.",
          "This evaluation application cannot call external providers. Choose a policy and dataset for an authorized application.")
        : tr("Cấu hình Evaluation chưa hợp lệ. Hãy kiểm tra dataset, policy, model baseline và rubric đã chọn.",
          "The evaluation configuration is invalid. Check the selected dataset, policy, baseline model, and rubric."))
      : tr("Không thể hoàn tất thao tác Evaluation. Hãy thử lại.", "Could not complete the Evaluation action. Please try again."));
    this.name = "EvaluationHttpError";
  }
}

function identifier(value: string) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(value)) throw new EvaluationHttpError(404);
  return encodeURIComponent(value);
}

/** getRandomValues dùng được cả khi dashboard chạy qua HTTP. */
export function newIdempotencyKey(): string {
  const bytes = globalThis.crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** Create once per user submission. Reuse the same instance for every retry. */
export class EvaluationSubmission {
  readonly bodyJSON: string;
  constructor(body: EvaluationRunInput, readonly idempotencyKey: string = newIdempotencyKey()) {
    if (!/^[A-Za-z0-9_-]{1,128}$/.test(idempotencyKey)) throw new Error("Invalid idempotency key");
    this.bodyJSON = JSON.stringify(body);
    Object.freeze(this);
  }
}

type Options = { method?: "GET" | "POST" | "DELETE"; body?: unknown; bodyJSON?: string; query?: ReportQuery | { limit?: number; cursor?: string }; signal?: AbortSignal; key?: string };
async function request<T>(token: string, path: string, options: Options = {}): Promise<T> {
  const url = new URL(`${apiBase}/api/v1${path}`);
  for (const [key, value] of Object.entries(options.query ?? {})) if (value !== undefined) url.searchParams.set(key, String(value));
  const body = options.bodyJSON ?? (options.body === undefined ? undefined : JSON.stringify(options.body));
  const response = await fetch(url, {
    method: options.method ?? "GET", cache: "no-store", signal: options.signal,
    headers: { Accept: "application/json", Authorization: `Bearer ${token}`,
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(options.key ? { "Idempotency-Key": options.key } : {}) }, body,
  });
  if (!response.ok) {
    let code: string | undefined, requestId: string | undefined;
    let reason: "APP_EGRESS_DENIED" | undefined;
    try {
      const error: unknown = await response.json();
      if (error && typeof error === "object") {
        if ("error" in error && error.error && typeof error.error === "object") {
          const envelope = error.error;
          if ("code" in envelope && typeof envelope.code === "string" && /^[A-Z_]{1,64}$/.test(envelope.code)) code = envelope.code;
          if ("details" in envelope && envelope.details && typeof envelope.details === "object"
              && "reason" in envelope.details && envelope.details.reason === "APP_EGRESS_DENIED") reason = envelope.details.reason;
        }
        if ("request_id" in error && typeof error.request_id === "string" && /^[A-Za-z0-9_-]{1,128}$/.test(error.request_id)) requestId = error.request_id;
      }
    } catch { /* HTML/error bodies must never become user-visible diagnostics. */ }
    throw new EvaluationHttpError(response.status, code, requestId, reason);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

const admin = "/admin/evaluations";
const appReport = (appId: string, reportId: string) => `/applications/${identifier(appId)}/evaluation-reports/${identifier(reportId)}`;
const casePath = (reportPath: string, caseId: string, strategy: EvaluationStrategy, repetition: number) => {
  const search = new URLSearchParams({ strategy, repetition: String(repetition) });
  return `${reportPath}/cases/${identifier(caseId)}?${search}`;
};
export type EvaluationRunSummary = {
  run_id: string;
  kind: EvaluationKind;
  status: EvaluationRunView["status"];
  policy_id: string;
  policy_version: string;
  dataset_id: string;
  dataset_version: string;
  created_at: string;
};
export type EvaluationOptions = {
  execution_mode: ExecutionMode;
  execution_profile: string;
  rubrics: RubricVersion[];
  criteria: RegressionCriteria[];
  runs: EvaluationRunSummary[];
};
export const getEvaluationOptions = (token: string, signal?: AbortSignal) => request<EvaluationOptions>(token, `${admin}/options`, { signal });
export const getEvaluationDatasets = (token: string, query?: { limit?: number; cursor?: string }, signal?: AbortSignal) => request<Page<DatasetMetadata>>(token, `${admin}/datasets`, { query, signal });
export const createEvaluationDataset = (token: string, body: DatasetInput, signal?: AbortSignal) => request<DatasetMetadata>(token, `${admin}/datasets`, { method: "POST", body, signal });
export const publishEvaluationDataset = (token: string, datasetId: string, version: string, signal?: AbortSignal) => request<DatasetMetadata>(token, `${admin}/datasets/${identifier(datasetId)}/versions/${identifier(version)}/publish`, { method: "POST", signal });
export const startEvaluation = (token: string, submission: EvaluationSubmission, signal?: AbortSignal) => request<RunAccepted>(token, `${admin}/runs`, { method: "POST", bodyJSON: submission.bodyJSON, key: submission.idempotencyKey, signal });
export const resumeEvaluationRun = (token: string, runId: string, signal?: AbortSignal) => request<RunAccepted>(token, `${admin}/runs/${identifier(runId)}/resume`, { method: "POST", signal });
function paretoPath(reportPath: string, reports: readonly string[]) {
  const search = new URLSearchParams();
  reports.forEach((report) => search.append("compare", report));
  return `${reportPath}/pareto?${search}`;
}
export const getEvaluationPareto = (token: string, runId: string, reports: readonly string[], signal?: AbortSignal) =>
  request<ParetoComparison>(token, paretoPath(`${admin}/runs/${identifier(runId)}`, reports), { signal });
export const getAppEvaluationPareto = (token: string, appId: string, reportId: string, reports: readonly string[], signal?: AbortSignal) =>
  request<ParetoComparison>(token, paretoPath(appReport(appId, reportId), reports), { signal });
export const getEvaluationRun = (token: string, runId: string, query?: ReportQuery, signal?: AbortSignal) => request<EvaluationRunView>(token, `${admin}/runs/${identifier(runId)}`, { query, signal });
export const getEvaluationCases = (token: string, runId: string, query?: ReportQuery, signal?: AbortSignal) => request<Page<EvaluationCaseView>>(token, `${admin}/runs/${identifier(runId)}/cases`, { query, signal });
export const getEvaluationCase = (token: string, runId: string, ref: CaseReference, signal?: AbortSignal) => request<EvaluationCaseView>(token, casePath(`${admin}/runs/${identifier(runId)}`, ref.case_id, ref.strategy, ref.repetition), { signal });
export const exportEvaluationReport = (token: string, runId: string, query?: ReportQuery, signal?: AbortSignal) => request<EvaluationExport>(token, `${admin}/runs/${identifier(runId)}/export`, { query, signal });
export const shareEvaluationReport = (token: string, reportId: string, applicationId: string, signal?: AbortSignal) => request<ReportGrant>(token, `${admin}/reports/${identifier(reportId)}/shares`, { method: "POST", body: { application_id: applicationId }, signal });
export const revokeEvaluationShare = (token: string, reportId: string, applicationId: string, signal?: AbortSignal) => request<void>(token, `${admin}/reports/${identifier(reportId)}/shares/${identifier(applicationId)}`, { method: "DELETE", signal });
export const getAppEvaluationReport = (token: string, appId: string, reportId: string, query?: ReportQuery, signal?: AbortSignal) => request<ReportProjection>(token, appReport(appId, reportId), { query, signal });
export const getAppEvaluationCases = (token: string, appId: string, reportId: string, query?: ReportQuery, signal?: AbortSignal) => request<Page<EvaluationCaseView>>(token, `${appReport(appId, reportId)}/cases`, { query, signal });
export const getAppEvaluationCase = (token: string, appId: string, reportId: string, ref: CaseReference, signal?: AbortSignal) => request<EvaluationCaseView>(token, casePath(appReport(appId, reportId), ref.case_id, ref.strategy, ref.repetition), { signal });
export const exportAppEvaluationReport = (token: string, appId: string, reportId: string, query?: ReportQuery, signal?: AbortSignal) => request<EvaluationExport>(token, `${appReport(appId, reportId)}/export`, { query, signal });
export const publishEvaluationQuality = (token: string, reportId: string, body: QualityPublicationInput, signal?: AbortSignal) => request<QualityObservation>(token, `${admin}/reports/${identifier(reportId)}/quality-publications`, { method: "POST", body, signal });
