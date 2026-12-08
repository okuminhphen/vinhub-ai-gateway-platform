import { requestApi } from "./f02Api";
import type { PolicyVersion, SmartRoutingObjective } from "./f03Api";

export type ScenarioKind = "baseline" | "smart_routing" | "fixed_model";
export type ParetoStatus = "frontier" | "dominated" | "excluded";
export type ParetoExclusion = "MISSING_METRIC" | "INCOMPLETE_COVERAGE" | "NO_ELIGIBLE_ROUTE";
export type ParetoQualityAxis = "f05_quality_score" | "expected_suitability" | "none";

export type FailureStage =
  | "guardrail_safety"
  | "router_jev"
  | "candidate_filter"
  | "provider_execution"
  | "fallback_budget"
  | "degradation_drift";

export type Severity = "critical" | "high" | "medium" | "low";

export type SimulationScenarioInput = {
  id: string;
  name: string;
  kind: ScenarioKind;
  objective?: SmartRoutingObjective | null;
  fixed_model_id?: string | null;
  blocked_model_ids?: string[];
};

export type TraceSimulationRequest = {
  application_id?: string | null;
  start?: string | null;
  end?: string | null;
  policy_version?: string | null;
  sample_limit?: number;
  include_default_presets?: boolean;
  scenarios?: SimulationScenarioInput[];
};

export type Coverage = { available: number; total: number };

export type ScenarioMetrics = {
  total_cost_usd: string | null;
  average_cost_usd: string | null;
  average_latency_ms: number | null;
  p50_latency_ms: number | null;
  p95_latency_ms: number | null;
  quality_score: number | null;
  quality_source: string | null;
  expected_suitability: number | null;
  estimated_error_rate: number | null;
  fallback_risk_rate: number | null;
  no_route_count: number;
  model_distribution: { model_id: string; request_count: number; share: number }[];
  coverage: {
    cost: Coverage;
    latency: Coverage;
    quality: Coverage;
    suitability: Coverage;
    jev_decisions: Coverage;
  };
  measurement_mode: "measured" | "estimated";
};

export type ScenarioDelta = {
  cost_delta_usd: string | null;
  cost_delta_pct: number | null;
  p95_latency_delta_ms: number | null;
  quality_delta: number | null;
  suitability_delta: number | null;
  error_rate_delta: number | null;
};

export type SimulatedParetoPoint = {
  scenario_id: string;
  name: string;
  kind: ScenarioKind;
  is_baseline: boolean;
  configuration: string;
  objective: SmartRoutingObjective | null;
  fixed_model_id: string | null;
  blocked_model_ids: string[];
  metrics: ScenarioMetrics;
  delta_vs_baseline: ScenarioDelta | null;
  status: ParetoStatus;
  dominated_by: string[];
  exclusions: ParetoExclusion[];
};

export type TraceSimulationResponse = {
  application_id: string | null;
  window_start: string;
  window_end: string;
  policy_version: string | null;
  scanned_traces: number;
  eligible_traces: number;
  excluded_trace_counts: {
    cache_hit: number;
    simulated_timeout: number;
    cancelled: number;
    guardrail_blocked: number;
    explicit_model: number;
    missing_usage: number;
  };
  truncated: boolean;
  pareto_quality_axis: ParetoQualityAxis;
  assumptions: string[];
  available_models: string[];
  points: SimulatedParetoPoint[];
};

export type FailureSlice = {
  application_id: string | null;
  model_id: string | null;
  provider_id: string | null;
  policy_version: string | null;
  error_code: string | null;
  exclusion_reason: string | null;
};

export type SuggestedFix = {
  label: string;
  action_type:
    | "block_model"
    | "add_fallback"
    | "adjust_weights"
    | "raise_cost_cap"
    | "inspect_provider"
    | "review_guardrail";
  rationale: string;
  simulation_scenario: SimulationScenarioInput | null;
};

export type FailureHotspot = {
  hotspot_id: string;
  stage: FailureStage;
  severity: Severity;
  title: string;
  summary: string;
  slice: FailureSlice;
  affected_requests: number;
  share_of_requests: number;
  wasted_cost_usd: string;
  wasted_latency_ms: number;
  baseline_value: number | null;
  current_value: number | null;
  metric_unit: string | null;
  impact_score: number;
  evidence_trace_ids: string[];
  suggested_fix: SuggestedFix | null;
};

export type StageSummary = {
  stage: FailureStage;
  affected_requests: number;
  share_of_requests: number;
  wasted_cost_usd: string;
  hotspot_count: number;
};

export type TraceDiagnosticsResponse = {
  application_id: string | null;
  window_start: string;
  window_end: string;
  baseline_start: string;
  baseline_end: string;
  policy_version: string | null;
  scanned_traces: number;
  baseline_traces: number;
  overall_error_rate: number | null;
  overall_fallback_rate: number | null;
  total_wasted_cost_usd: string;
  stage_summaries: StageSummary[];
  hotspots: FailureHotspot[];
  truncated: boolean;
};

export type CreateDraftFromSimulationInput = {
  scenario_id: string;
  name: string;
  objective: SmartRoutingObjective;
  blocked_model_ids?: string[];
  reason: string;
  policy_id?: string | null;
};

export const traceSimulationApi = {
  runSimulation(body: TraceSimulationRequest) {
    return requestApi<TraceSimulationResponse>("POST", "/observability/simulations/run", body);
  },

  fetchDiagnostics(params: {
    application_id?: string | null;
    from?: string | null;
    to?: string | null;
    policy_version?: string | null;
    sample_limit?: number;
  }) {
    const query = new URLSearchParams();
    if (params.application_id) query.set("application_id", params.application_id);
    if (params.from) query.set("from", params.from);
    if (params.to) query.set("to", params.to);
    if (params.policy_version) query.set("policy_version", params.policy_version);
    if (params.sample_limit) query.set("sample_limit", String(params.sample_limit));
    const qs = query.toString();
    return requestApi<TraceDiagnosticsResponse>("GET", `/observability/diagnostics${qs ? `?${qs}` : ""}`);
  },

  createDraftFromSimulation(applicationId: string, body: CreateDraftFromSimulationInput) {
    return requestApi<PolicyVersion>(
      "POST",
      `/admin/applications/${encodeURIComponent(applicationId)}/simulations/create-draft`,
      body,
    );
  },
};
