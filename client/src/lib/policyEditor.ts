import type { PolicyInput, RuntimeLimits } from "./f03Api";

type Constraints = PolicyInput["constraints"];
type ConstraintFields = { budget: string; latency: string };
type RoutingConstraintFields = ConstraintFields & { inputLimit: string };

export function initialInputLimit(existing?: Constraints | null): string {
  return String(existing?.max_input_tokens ?? "");
}

function limitError(
  value: string, serverLimit: number, savedLimit: number | string | null | undefined,
  isValid: (limit: number) => boolean,
) {
  if (!value.trim()) return undefined;
  const limit = Number(value);
  if (!isValid(limit)) return "invalid";
  // Saved values can be carried forward because the gateway still applies the server ceiling.
  if (limit > serverLimit && limit !== Number(savedLimit)) return "above_server";
  return undefined;
}

export function inputLimitError(value: string, serverLimit: number, savedLimit?: number | null) {
  return limitError(value, serverLimit, savedLimit, (limit) => Number.isInteger(limit) && limit >= 128);
}

export function initialRoutingConstraintFields(existing?: Constraints | null): RoutingConstraintFields {
  return {
    budget: existing?.max_cost_per_request_usd ?? "",
    latency: String(existing?.max_latency_ms ?? ""),
    inputLimit: initialInputLimit(existing),
  };
}

export function routingConstraintErrors(fields: RoutingConstraintFields, limits: RuntimeLimits, existing?: Constraints | null) {
  return {
    budget: limitError(
      fields.budget, Number(limits.max_cost_usd), existing?.max_cost_per_request_usd,
      (limit) => Number.isFinite(limit) && limit > 0,
    ),
    latency: limitError(
      fields.latency, limits.request_timeout_ms, existing?.max_latency_ms,
      (limit) => Number.isInteger(limit) && limit > 0,
    ),
    inputLimit: inputLimitError(fields.inputLimit, limits.max_input_tokens, existing?.max_input_tokens),
  };
}

export function routingConstraintsForSave(fields: RoutingConstraintFields): Constraints {
  return {
    max_cost_per_request_usd: fields.budget.trim() || null,
    max_latency_ms: fields.latency.trim() ? Number(fields.latency) : null,
    max_input_tokens: fields.inputLimit.trim() ? Number(fields.inputLimit) : null,
    quality_floor: null,
  };
}
