import { requestApi } from "./f02Api";
import type { RouterCatalog } from "./routingReason";
import { tr } from "./i18n";

export type Provider = {
  id: string;
  name: string;
  base_url: string;
  secret_ref: string;
  kind: "external" | "internal";
  status: "active" | "disabled";
  verified_at: string | null;
  credential_last4: string | null;
};

export type Price = { price_in: string | null; price_out: string | null; effective_from: string };
export type PriceInput = { price_in: string; price_out: string; effective_from?: string };
export type CatalogModel = {
  id: string;
  provider_id: string;
  model_name: string;
  display_name?: string | null;
  description?: string | null;
  enabled: boolean;
  context_limit: number | null;
  capabilities: Record<string, unknown>;
  prices: Price[];
  verified_at: string | null;
  metadata_source?: string | null;
  metadata_updated_at?: string | null;
};
export type RoutingStrategy = "balanced" | "cost_optimized" | "quality_optimized" | "latency_optimized" | "custom";
export type SmartRoutingObjective = {
  strategy: RoutingStrategy;
  suitability_weight: number;
  cost_weight: number;
  latency_weight: number;
  allowed_model_ids: string[];
  allowed_provider_ids: string[];
  max_estimated_cost_usd: string | null;
  min_selection_probability: number | null;
  explicit_fallback_models: string[];
};
export const difficulties = ["easy", "medium", "hard"] as const;
export type Difficulty = (typeof difficulties)[number];
export type RoutingRule = { task_type: string; difficulty: Difficulty; primary_model: string; fallback_models: string[] };
export const fallbackErrors = [
  { id: "timeout", get label() { return tr("Hết thời gian chờ", "Timeout"); } },
  { id: "rate_limited", label: "HTTP 429" },
  { id: "server_error", label: "HTTP 5xx" },
  { id: "connection", get label() { return tr("Lỗi kết nối", "Connection error"); } },
  { id: "auth", label: "HTTP 401/403" },
] as const;
export type FallbackError = (typeof fallbackErrors)[number]["id"];
export type ResponseCachePolicy = {
  enabled: boolean;
  ttl_seconds: number;
  data_classification: "synthetic" | "internal_non_sensitive" | null;
};
export type InjectionAction = "flag" | "block";
export type PolicyInput = {
  name: string;
  application_id: string | null;
  rules: RoutingRule[];
  smart_routing?: SmartRoutingObjective | null;
  uncertain_difficulty: Difficulty;
  on_exhausted: "error" | "global_fallback";
  global_fallback_models: string[];
  fallback_on: FallbackError[];
  injection_action?: InjectionAction;
  response_cache: ResponseCachePolicy;
  constraints: {
    max_cost_per_request_usd: string | null;
    quality_floor: number | null;
    max_latency_ms: number | null;
    max_input_tokens?: number | null;
  };
};

export type PolicyStatus = "draft" | "evaluating" | "passed" | "failed" | "expired" | "active" | "superseded";
export type PolicyVersion = PolicyInput & {
  id: string; version: string; status: PolicyStatus; config_hash: string;
  scope: "global" | "application" | "shared";
  published_at: string | null;
  latest_evaluation_run_id: string | null; criteria_approved_by: string | null;
};
export type PolicyValidation = { valid: boolean; issues: { code: string; path: string; message: string }[] };
export type Activation = {
  id: string; action: "activate" | "rollback"; policy_id: string; application_id: string | null;
  version: string; previous_version: string | null; actor_id: string; evaluation_run_id: string | null; created_at: string; reason: string | null;
};
type List<T> = { items: T[] };
export type RuntimeCheck = {
  application_id: string | null;
  version: string;
  evaluation_run_id: string | null;
  status: "match" | "drift" | "unverified";
  reason: "FINGERPRINT_MISMATCH" | "RUNTIME_UNAVAILABLE" | "EVIDENCE_UNAVAILABLE" | "FINGERPRINT_NOT_RECORDED" | null;
};
export type RuntimeLimits = {
  max_cost_usd: string;
  max_input_tokens: number;
  request_timeout_ms: number;
  attempt_timeout_ms: number;
};
export type ActivePolicyAssignment = {
  application_id: string | null;
  version: string;
  policy_id?: string;
  name?: string;
  smart_routing?: SmartRoutingObjective | null;
  fallback_on?: FallbackError[];
  response_cache?: ResponseCachePolicy;
  config_hash?: string;
};
export type ActivePolicyEntry = ActivePolicyAssignment;
export type PolicyDeployment = {
  version: string;
  published_at: string;
  activations: { application_id: string; action: "activate" | "rollback"; previous_version: string | null }[];
};
export type PolicyList = List<PolicyVersion> & {
  active_versions: ActivePolicyAssignment[];
  production_gate_available: boolean;
  runtime_drift_mode: "warn" | "off";
  runtime_checks: RuntimeCheck[];
  runtime_limits: RuntimeLimits;
};
type ModelEdit = Pick<CatalogModel, "enabled" | "context_limit" | "capabilities"> & { price?: PriceInput };
type ProviderInput = Omit<Provider, "id" | "verified_at" | "credential_last4"> & { api_key?: string };

const policyPath = "/admin/routing-policies";
const idPath = (path: string, id: string) => path + "/" + encodeURIComponent(id);
const modelsPath = "/admin/models";
const providersPath = "/admin/providers";

export const f03Api = {
  providers: () => requestApi<List<Provider>>("GET", providersPath),
  addProvider: (provider: ProviderInput) => requestApi<Provider>("POST", providersPath, provider),
  editProvider: (id: string, changes: Partial<Omit<ProviderInput, "kind">> & { verify?: boolean }) =>
    requestApi<Provider>("PATCH", idPath(providersPath, id), changes),
  availableModels: (providerId: string) =>
    requestApi<List<{ id: string }>>("GET", idPath(providersPath, providerId) + "/available-models"),
  models: () => requestApi<List<CatalogModel>>("GET", modelsPath),
  routerModels: () => requestApi<RouterCatalog>("GET", "/admin/router/models"),
  addModel: (model: ModelEdit & Pick<CatalogModel, "provider_id" | "model_name">) =>
    requestApi<CatalogModel>("POST", modelsPath, model),
  editModel: (id: string, changes: Partial<ModelEdit> & { verify?: boolean }) => requestApi<CatalogModel>("PATCH", idPath(modelsPath, id), changes),
  refreshModelMetadata: (id: string, fetchRemote = false) =>
    requestApi<{ model: CatalogModel }>("POST", idPath(modelsPath, id) + `/refresh-metadata?fetch_remote=${fetchRemote}`),
  policies: () => requestApi<PolicyList>("GET", policyPath),
  versions: (id: string) => requestApi<List<PolicyVersion>>("GET", idPath(policyPath, id) + "/versions"),
  addPolicy: (policy: PolicyInput & { scope?: "shared" }) => requestApi<PolicyVersion>("POST", policyPath, policy),
  editPolicy: (id: string, policy: Omit<PolicyInput, "application_id">) =>
    requestApi<PolicyVersion>("PATCH", idPath(policyPath, id), policy),
  validate: (policy: PolicyVersion) => requestApi<PolicyValidation>(
    "POST", idPath(policyPath, policy.id) + "/validate?version=" + encodeURIComponent(policy.version),
  ),
  activate: (policy: PolicyVersion, reason: string, action: Activation["action"]) => requestApi<Activation>(
    "POST", idPath(policyPath, policy.id) + "/" + action,
    { version: policy.version, confirm: true, reason },
  ),
  deploy: (policy: PolicyVersion, appIds: string[], reason: string) => requestApi<PolicyDeployment>(
    "POST", idPath(policyPath, policy.id) + "/deploy",
    { version: policy.version, application_ids: appIds, confirm: true, reason },
  ),
  history: () => requestApi<List<Activation>>("GET", policyPath + "/activations"),
};

export const messageOf = (error: unknown) => error instanceof Error ? error.message : tr("Yêu cầu không thành công.", "The request failed.");
