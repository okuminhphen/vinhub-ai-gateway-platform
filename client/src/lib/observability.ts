import { apiBase } from "./api";
import { tr } from "./i18n";

export type RequestStatus = "success" | "error" | "cancelled";
export const requestErrorCodes = [
  "PROVIDER_ERROR", "NO_ROUTE", "GATEWAY_TIMEOUT", "INTERNAL_ERROR", "OUTPUT_TOKEN_LIMIT", "EMPTY_COMPLETION", "SAFETY_BLOCKED",
] as const;
export const attemptErrorCodes = [
  "PROVIDER_ERROR", "ATTEMPT_TIMEOUT", "SIMULATED_TIMEOUT", "INTERNAL_ERROR", "OUTPUT_TOKEN_LIMIT", "EMPTY_COMPLETION",
  "PROVIDER_RATE_LIMITED", "PROVIDER_SERVER_ERROR", "PROVIDER_CONNECTION_ERROR", "PROVIDER_BAD_REQUEST",
  "PROVIDER_AUTH_ERROR", "PROVIDER_CONTENT_REJECTED",
] as const;
export const attemptStatuses = ["success", "error", "cancelled", "timeout"] as const;
/** Cùng allowlist với SafetyFlag ở backend. */
export const safetyFlags = ["prompt_injection"] as const;
export type SafetyFlag = typeof safetyFlags[number];
export const safetyFlagLabels: Record<SafetyFlag, string> = { prompt_injection: "Prompt injection" };
type AttemptStatus = typeof attemptStatuses[number];
type Coverage = { available: number; total: number };

type Measurements = {
  total_requests: number;
  total_attempts: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  total_cost_usd: string | null;
  average_cost_usd: string | null;
  average_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  coverage: {
    tokens: Coverage;
    cost_attempts: Coverage;
    cost_requests: Coverage;
    latency: Coverage;
  };
};

export type DailyMetrics = Pick<Measurements,
  "total_requests" | "total_cost_usd" | "total_tokens" | "p95_latency_ms" | "coverage"
> & { date: string; error_rate: number };

export type ProviderMetrics = Pick<Measurements, "total_attempts" | "total_tokens" | "total_cost_usd"> & {
  provider_id: string | null;
  provider_name: string | null;
  coverage: Pick<Measurements["coverage"], "tokens" | "cost_attempts">;
};

export type CacheLatency = { p50_latency_ms: number | null; p95_latency_ms: number | null };
export type CacheMetrics = {
  hits: number; misses: number; bypasses: number; hit_rate: number | null;
  hit_latency: CacheLatency; miss_latency: CacheLatency;
};
export type Difficulty = "easy" | "medium" | "hard";
export type RoutingDistributionEntry = { difficulty: Difficulty | null; model_id: string | null; request_count: number };
export type CostComparison = {
  model_id: string | null;
  is_default: boolean;
  candidate_model_ids: string[];
  /** Hai tổng tiền tính trên cùng các request trong coverage.available. */
  estimated_cost_usd: string | null;
  actual_cost_usd: string | null;
  coverage: Coverage;
  estimated: true;
  ignores_output_token_difference: true;
};

export type MetricsSummary = Measurements & {
  classifier_cost_usd?: string | null;
  classifier_cost_coverage?: Coverage;
  routing_distribution?: RoutingDistributionEntry[];
  cost_comparison?: CostComparison;
  cache?: CacheMetrics;
  successful_requests: number;
  error_count: number;
  cancelled_count: number;
  fallback_count: number;
  success_rate: number | null;
  error_rate: number | null;
  fallback_rate: number | null;
  model_distribution: { model_id: string | null; request_count: number }[];
  daily_requests: { date: string; total_requests: number }[];
  daily_metrics: DailyMetrics[];
  provider_breakdown: ProviderMetrics[];
};

export type ModelMetrics = Measurements & {
  model_id: string;
  successful_attempts: number;
  failed_count: number;
  timeout_count: number;
  cancelled_count: number;
  error_rate: number | null;
  quality: {
    application_id: string;
    model_id: string;
    score: number;
    source: string;
    source_type?: "fixture" | "live" | "imported_benchmark" | null;
  }[] | null;
};

type RoutingMetadata = {
  selected_model: string;
  actual_model: string | null;
  policy_version: string;
  difficulty_source?: "explicit" | null;
  reason: string | null;
  fallback_models: string[];
};

type TokenUsage = {
  prompt_tokens: number;
  completion_tokens: number;
  total_tokens: number;
};

export type RequestHistoryItem = {
  id: string;
  application_id: string;
  created_at: string;
  status: RequestStatus;
  routing: RoutingMetadata | null;
  latency_ms: number | null;
  estimated_cost_usd: string | null;
  fallback_used: boolean;
  error_code: string | null;
};

export type RequestHistoryPage = {
  items: RequestHistoryItem[];
  next_cursor: string | null;
};

export type ModelCall = {
  model_id: string;
  attempt_number: number;
  dispatched_at: string;
  status: AttemptStatus;
  latency_ms: number | null;
  usage: TokenUsage | null;
  estimated_cost_usd: string | null;
  error_code: string | null;
};

export type RequestTrace = RequestHistoryItem & {
  experiment?: {
    experiment_id: string; assigned_arm: "A" | "B"; served_arm: "A" | "B";
    served_policy_version: string; served_config_hash: string; mismatch_reason: string | null;
  } | null;
  cache?: "hit" | "miss" | "bypass" | null;
  classification: {
    task_type: string;
    difficulty: "easy" | "medium" | "hard";
    confidence: number | null;
  } | null;
  attempts: ModelCall[];
  /** Lượt gọi LLM phụ (classifier): tính vào chi phí request, không thuộc chuỗi fallback. */
  auxiliary_calls?: ModelCall[];
  usage: TokenUsage | null;
  pii_masked_count: number | null;
  safety_flags?: SafetyFlag[];
};

export type MetricsFilters = {
  from?: string;
  to?: string;
  application_id?: string;
  model_id?: string;
};

export type SummaryFilters = MetricsFilters & { compare_model_id?: string };

export type HistoryFilters = MetricsFilters & {
  status?: RequestStatus;
  fallback_used?: boolean;
  error_code?: typeof requestErrorCodes[number];
  attempt_status?: AttemptStatus;
  attempt_error_code?: typeof attemptErrorCodes[number];
  safety_flag?: SafetyFlag;
  cursor?: string;
  limit?: number;
};

export type DiagnosticCounts = { events: number; denominator: number; rate: number | null };
type DiagnosticWindow = { start: string; end: string; traces_read: number; truncated: boolean; complete: boolean };
export type DiagnosticGroup = {
  category: "provider" | "request" | "safety" | "simulation";
  stage: "classifier" | "primary" | "fallback" | "guardrail" | "unknown";
  model_id: string | null;
  provider_id: string | null;
  provider_name: string | null;
  signal: string;
  denominator_kind: "attempt" | "request";
  current: DiagnosticCounts;
  baseline: DiagnosticCounts;
  delta_pp: number | null;
  affected_requests: number;
  recovered_requests: number;
  trace_ids: string[];
  status: "increased" | "below_threshold" | "insufficient_sample" | "incomplete_data";
};
export type TraceDiagnosticReport = {
  application_id: string;
  current: DiagnosticWindow;
  baseline: DiagnosticWindow;
  groups: DiagnosticGroup[];
};
type DiagnosticFilters = { application_id: string; end: string; window_hours: 1 | 24 };

export type AlertMetric = "total_cost_usd" | "p95_latency_ms";
export type AlertUnit = "USD" | "ms";
export type AlertWindow = 1 | 24;
export type AlertFilters = Pick<MetricsFilters, "application_id" | "from" | "to">;

export type Alert = {
  id: string;
  threshold_id: string;
  threshold_version: number;
  metric: AlertMetric;
  application_id: string | null;
  unit: AlertUnit;
  threshold: string;
  measured_value: string;
  window_start: string;
  window_end: string;
  created_at: string;
};

export type AlertThresholdInput = {
  metric: AlertMetric;
  application_id: string | null;
  threshold: string;
  window_hours: AlertWindow;
  enabled?: boolean;
};

export type AlertThreshold = Omit<AlertThresholdInput, "enabled"> & {
  id: string;
  unit: AlertUnit;
  enabled: boolean;
  version: number;
  effective_from: string;
};

export type AlertThresholdPatch = Partial<Pick<AlertThreshold, "threshold" | "window_hours" | "enabled">>;

export class ObservabilityHttpError extends Error {
  readonly status: number;

  constructor(status: number) {
    super(status === 404 ? tr("Không tìm thấy tài nguyên.", "Resource not found.") : tr("Không tải được dữ liệu theo dõi.", "Could not load monitoring data."));
    this.name = "ObservabilityHttpError";
    this.status = status;
  }
}

export type RequestLocation = Omit<HistoryFilters, "limit"> & { role?: string; request_id?: string };

export function requestHistoryHref(filters: RequestLocation = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const query = params.toString();
  return query ? `/requests?${query}` : "/requests";
}

export function requestTraceHref(requestId: string, filters: Omit<RequestLocation, "request_id"> = {}) {
  return requestHistoryHref({ ...filters, request_id: requestId });
}

type RequestOptions = { filters?: HistoryFilters | SummaryFilters | DiagnosticFilters; signal?: AbortSignal } & (
  | { method?: "GET"; body?: never }
  | { method: "POST" | "PATCH"; body: AlertThresholdInput | AlertThresholdPatch }
);

async function request<T>(path: string, token: string, options: RequestOptions = {}): Promise<T> {
  const { filters = {}, signal, method = "GET", body } = options;
  const url = new URL(`${apiBase}/api/v1${path}`);
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined) url.searchParams.set(key, String(value));
  }
  const response = await fetch(url, {
    method,
    headers: {
      Accept: "application/json",
      Authorization: `Bearer ${token}`,
      ...(body ? { "Content-Type": "application/json" } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw new ObservabilityHttpError(response.status);
  return response.json() as Promise<T>;
}

export function getTraceDiagnostics(token: string, filters: DiagnosticFilters, signal?: AbortSignal) {
  return request<TraceDiagnosticReport>("/metrics/trace-diagnostics", token, { filters, signal });
}

export function getMetricsSummary(token: string, filters?: SummaryFilters, signal?: AbortSignal) {
  return request<MetricsSummary>("/metrics/summary", token, { filters, signal });
}

export function getMetricsByModel(token: string, filters?: MetricsFilters, signal?: AbortSignal) {
  return request<ModelMetrics[]>("/metrics/by-model", token, { filters, signal });
}

export function getRequestHistory(token: string, filters?: HistoryFilters, signal?: AbortSignal) {
  return request<RequestHistoryPage>("/requests", token, {
    filters: { ...filters, limit: filters?.limit ?? 25 }, signal,
  });
}

export async function getRequestTrace(token: string, requestId: string, signal?: AbortSignal) {
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(requestId)) {
    throw new ObservabilityHttpError(404);
  }
  return request<RequestTrace>(`/requests/${encodeURIComponent(requestId)}`, token, { signal });
}

export function getAlerts(token: string, filters?: AlertFilters, signal?: AbortSignal) {
  return request<Alert[]>("/alerts", token, { filters, signal });
}

export function getAlertThresholds(token: string, signal?: AbortSignal) {
  return request<AlertThreshold[]>("/admin/alert-thresholds", token, { signal });
}

export function createAlertThreshold(token: string, body: AlertThresholdInput, signal?: AbortSignal) {
  return request<AlertThreshold>("/admin/alert-thresholds", token, { method: "POST", body, signal });
}

export function updateAlertThreshold(token: string, id: string, body: AlertThresholdPatch, signal?: AbortSignal) {
  const path = `/admin/alert-thresholds/${encodeURIComponent(id)}`;
  return request<AlertThreshold>(path, token, { method: "PATCH", body, signal });
}
