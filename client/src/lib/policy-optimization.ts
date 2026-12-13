import { requestApi } from "./f02Api";
import type { PolicyInput } from "./f03Api";

export type ProposalValue = string[] | string | number | null;
export type SmartRoutingSignal = {
  signal: "fallback" | "latency" | "cost" | "reliability";
  trace_ids: string[];
  sample_count: number;
  candidate_model_id: string | null;
  observed_p95_ms: number | null;
  candidate_p95_ms: number | null;
  observed_mean_cost_usd: string | null;
  candidate_mean_cost_usd: string | null;
  error_rate: string | null;
  remaining_budget_usd: string | null;
};

export type PolicyRef = { policy_id: string; version: string; config_hash: string };
export type PreferenceValues = {
  objective: "reliability" | "cost" | "latency";
  cost_limit_usd: string | null;
  p95_ms: number | null;
  quality_floor: string | null;
  scheduled: boolean;
};
export type Preferences = PreferenceValues & { version: number };
export type Decision = {
  action: "create_draft" | "dismiss";
  reason: string;
  draft_policy_id: string | null;
  draft_version: string | null;
};
export type Proposal = {
  id: string;
  mode: "optimize" | "bootstrap";
  status: "pending_review" | "draft_created" | "dismissed" | "stale";
  base: PolicyRef | null;
  effective: PolicyRef | null;
  preference_version: number;
  before: (PolicyInput & { scope?: "shared" | null }) | null;
  after: PolicyInput;
  diff: { field: string; before: ProposalValue; after: ProposalValue }[];
  eligible: boolean;
  validation: { valid: boolean; issues: { code: string; message: string }[] };
  decision: Decision | null;
  evidence: {
    observed: { requests: number; cost_coverage: number; p95_ms: number | null; window_start: string; window_end: string; truncated: boolean };
    signal?: { unrecovered_timeouts: number; candidate_successes: number; timeout_trace_ids: string[]; candidate_trace_ids: string[] };
    smart_routing_signal?: SmartRoutingSignal;
    estimates: { remaining_budget_usd: string; current_fallback_reservation_usd: string; proposed_fallback_reservation_usd: string } | null;
    assumptions?: string[];
    unmet_preferences: string[];
  };
};
export type ChatOutcome =
  "proposal_ready" | "no_signal" | "blocked" | "answered" | "no_tool" | "tool_error" | "model_unavailable";
export type ChatTurn = {
  session_id: string;
  answer: string;
  status: "ok" | "model_unavailable" | "tool_limit" | "tool_error" | "no_tool";
  outcome: ChatOutcome | null;
  reason: string | null;
  latency_ms: number | null;
  cost_usd: string | null;
  tools: string[];
  proposal_id: string | null;
};
export type ChatEntry = {
  role: "user" | "assistant"; content?: string; answer?: string; proposal_id?: string | null;
} & Partial<Pick<ChatTurn, "outcome" | "reason" | "latency_ms" | "cost_usd">>;
type ArmSummary = {
  assigned_requests: number; assigned_units: number; served_requests: number; completed: number;
  cost_coverage: number; latency_coverage: number; p95_ms: number | null;
  error_rate: number | null; cost_per_request: string | null; quality: number | null;
};
export function minimumLiveKeys(shareBps: number, samples: number): number {
  return Math.ceil(10000 * Math.max(5, samples) / Math.min(shareBps, 10000 - shareBps));
}

export type ExperimentMode = "fixture" | "live";
export type ExperimentAssignmentUnit = "request" | "gateway_key";
export type ExperimentInput = {
  policy_id: string; version: string; held_out_run_id?: string | null; mode: ExperimentMode;
  assignment_unit: ExperimentAssignmentUnit; eligible_key_ids: string[];
  share_bps: number; cost_cap_usd: string; ends_at: string; min_samples_per_arm: number;
  max_b_error_rate: string; primary_metric: "error_rate" | "p95_ms" | "cost_per_request";
};
export type Experiment = {
  id: string;
  status: "draft" | "running" | "stopped" | "completed";
  cost_committed: string;
  stop_reason: string | null;
  manifest: ExperimentInput & { a: PolicyRef; b: PolicyRef; version_number: 1 };
  results: { assignment_unit: ExperimentAssignmentUnit; warnings: string[]; arms: Record<"A" | "B", ArmSummary>; inconclusive: string[]; primary_metric_delta_b_minus_a: string | null;
    reservations: { pending: number; unknown_usage: number }; cost_coverage_complete: boolean };
};

export type Delivery = {
  alert_id: string;
  channel: "email" | "slack";
  status: "pending" | "sending" | "sent" | "retry_wait" | "failed" | "ambiguous";
  attempts: number;
  error_code: string | null;
};
export type Destination = Pick<Delivery, "channel"> & { destination_ref: string; enabled: boolean };

function path(app: string, suffix: string) {
  return `/admin/applications/${encodeURIComponent(app)}${suffix}`;
}
const headers = (value: string) => ({ "Idempotency-Key": value });

export const advisorApi = {
  preferences: (app: string) => requestApi<Preferences>("GET", path(app, "/policy-preferences")),
  savePreferences: (app: string, values: PreferenceValues, expected_version: number) =>
    requestApi<Preferences>("PATCH", path(app, "/policy-preferences"), { ...values, expected_version, confirmed: true }),
  proposals: (app: string) => requestApi<{ items: Proposal[] }>("GET", path(app, "/policy-proposals")),
  proposal: (app: string, id: string) => requestApi<Proposal>("GET", path(app, `/policy-proposals/${id}`)),
  decide: (app: string, proposal: Proposal, action: Decision["action"], reason: string, key: string) =>
    requestApi<Decision>("POST", path(app, `/policy-proposals/${proposal.id}/decision`), {
      action, reason, expected_base_version: proposal.base?.version ?? null,
      expected_base_hash: proposal.base?.config_hash ?? null, expected_preference_version: proposal.preference_version,
    }, headers(key)),
  postChat: (app: string, message: string, session_id: string | null, key: string) =>
    requestApi<ChatTurn>("POST", path(app, "/policy-chat"), { session_id, message }, headers(key)),
  chat: (app: string, id: string) => requestApi<{ messages: ChatEntry[] }>("GET", path(app, `/policy-chat/${id}`)),
  deleteChat: (app: string, id: string) => requestApi<void>("DELETE", path(app, `/policy-chat/${id}`)),
  experiments: (app: string) =>
    requestApi<{ items: Pick<Experiment, "id" | "status">[] }>("GET", path(app, "/routing-experiments")),
  experiment: (app: string, id: string) => requestApi<Experiment>("GET", path(app, `/routing-experiments/${id}`)),
  createExperiment: (app: string, body: ExperimentInput) =>
    requestApi<Experiment>("POST", path(app, "/routing-experiments"), body),
  decideExperiment: (app: string, id: string, action: "start" | "stop", reason: string, key: string) =>
    requestApi<Experiment>("POST", path(app, `/routing-experiments/${id}/${action}`),
      { confirm: true, manifest_version: 1, reason }, headers(key)),
  deliveries: (app: string) => requestApi<{ items: Delivery[] }>("GET", path(app, "/alert-deliveries")),
  destinations: (app: string) => requestApi<{ items: Destination[] }>("GET", path(app, "/alert-destinations")),
  setDestination: (app: string, value: Destination) =>
    requestApi<Destination>("PATCH", path(app, "/alert-destinations"), value),
};

