import { requestApi } from "./f02Api";

export type PolicyRef = { policy_id: string; version: string; config_hash: string };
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

export const policyOperationsApi = {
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

