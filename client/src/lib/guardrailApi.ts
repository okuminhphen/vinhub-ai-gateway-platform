import { requestApi } from "./f02Api";
import { tr } from "./i18n";

export type PiiAction = "off" | "mask" | "block";
export type GuardrailAction = "flag" | "block";
export type Sensitivity = "low" | "medium" | "high";
export type GuardrailPolicyStatus = "draft" | "active" | "superseded";

export const piiEntities = [
  { id: "email", get label() { return tr("Email", "Email"); } },
  { id: "phone", get label() { return tr("Số điện thoại", "Phone number"); } },
  { id: "credit_card", get label() { return tr("Thẻ tín dụng", "Credit card"); } },
  { id: "national_id", get label() { return tr("CCCD / CMND / SSN", "National ID / SSN"); } },
  { id: "api_key_secret", get label() { return tr("API key & Secret", "API keys & secrets"); } },
  { id: "ip_address", get label() { return tr("Địa chỉ IP", "IP address"); } },
] as const;

export type PiiEntityType = (typeof piiEntities)[number]["id"];

export type PiiGuardrailConfig = {
  enabled: boolean;
  input_action: PiiAction;
  output_action: PiiAction;
  entities: PiiEntityType[];
};

export type PromptInjectionGuardrailConfig = {
  enabled: boolean;
  action: GuardrailAction;
  sensitivity: Sensitivity;
  block_message: string;
};

export type EgressGuardrailConfig = {
  allow_external_providers: boolean;
  blocked_model_ids: string[];
  max_input_chars: number | null;
};

export type ContentFilterGuardrailConfig = {
  enabled: boolean;
  action: GuardrailAction;
  denied_topics: string[];
  blocked_keywords: string[];
  blocked_regexes: string[];
};

export type OutputGuardrailConfig = {
  enabled: boolean;
  block_prompt_leakage: boolean;
  blocked_keywords: string[];
  fallback_response: string;
};

export type GuardrailPolicyInput = {
  name: string;
  application_id: string;
  description: string;
  pii: PiiGuardrailConfig;
  prompt_injection: PromptInjectionGuardrailConfig;
  egress: EgressGuardrailConfig;
  content_filter: ContentFilterGuardrailConfig;
  output_guard: OutputGuardrailConfig;
};

export type GuardrailPolicyVersion = GuardrailPolicyInput & {
  id: string;
  version: string;
  status: GuardrailPolicyStatus;
  config_hash: string;
  created_by: string;
  created_at: string;
};

export type GuardrailPolicyList = {
  items: GuardrailPolicyVersion[];
  active_versions: { application_id: string; version: string }[];
};

export type GuardrailActivation = {
  id: string;
  action: "activate" | "rollback";
  policy_id: string;
  application_id: string;
  version: string;
  previous_version: string | null;
  actor_id: string;
  created_at: string;
  reason: string | null;
};

export type GuardrailPreset = {
  id: string;
  name: string;
  summary: string;
  pii: PiiGuardrailConfig;
  prompt_injection: PromptInjectionGuardrailConfig;
  egress: EgressGuardrailConfig;
  content_filter: ContentFilterGuardrailConfig;
  output_guard: OutputGuardrailConfig;
};

export type GuardrailRuleHit = {
  stage: "input" | "output";
  domain: "pii" | "prompt_injection" | "egress" | "content_filter" | "output_guard";
  action: "mask" | "flag" | "block";
  rule: string;
  detail: string;
};

export type GuardrailTestResult = {
  policy_id: string;
  version: string;
  decision: "allow" | "flag" | "block";
  safety_flags: string[];
  hits: GuardrailRuleHit[];
  sanitized_prompt: string;
  sanitized_output: string | null;
  block_message: string | null;
};

const basePath = "/admin/guardrail-policies";
const idPath = (id: string) => basePath + "/" + encodeURIComponent(id);

export const guardrailApi = {
  presets: () => requestApi<{ items: GuardrailPreset[] }>("GET", basePath + "/presets"),
  policies: () => requestApi<GuardrailPolicyList>("GET", basePath),
  versions: (id: string) => requestApi<{ items: GuardrailPolicyVersion[] }>("GET", idPath(id) + "/versions"),
  create: (input: GuardrailPolicyInput) => requestApi<GuardrailPolicyVersion>("POST", basePath, input),
  update: (id: string, input: Omit<GuardrailPolicyInput, "application_id">) =>
    requestApi<GuardrailPolicyVersion>("PATCH", idPath(id), input),
  activate: (policy: GuardrailPolicyVersion, reason: string, action: "activate" | "rollback") =>
    requestApi<GuardrailActivation>("POST", idPath(policy.id) + "/" + action, {
      version: policy.version,
      confirm: true,
      reason,
    }),
  history: () => requestApi<{ items: GuardrailActivation[] }>("GET", basePath + "/activations"),
  simulate: (policyId: string, payload: { version?: string; prompt: string; sample_output?: string }) =>
    requestApi<GuardrailTestResult>("POST", idPath(policyId) + "/test", payload),
};
