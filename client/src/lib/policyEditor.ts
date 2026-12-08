import type { PolicyInput, RoutingRule, RuntimeLimits } from "./f03Api";

type Constraints = PolicyInput["constraints"];
type ConstraintFields = { budget: string; latency: string };
type RoutingConstraintFields = ConstraintFields & { inputLimit: string };

export function initialConstraintFields(existing: Constraints | null, limits: RuntimeLimits): ConstraintFields {
  if (!existing) return { budget: limits.max_cost_usd, latency: String(limits.request_timeout_ms) };
  return { budget: existing.max_cost_per_request_usd ?? "", latency: String(existing.max_latency_ms ?? "") };
}

export function constraintErrors(
  fields: ConstraintFields, limits: RuntimeLimits, existing: Constraints | null,
): Partial<ConstraintFields> {
  const errors: Partial<ConstraintFields> = {};
  // A value already stored can be carried forward because the gateway still applies its ceiling.
  if (fields.budget !== existing?.max_cost_per_request_usd && Number(fields.budget) > Number(limits.max_cost_usd)) {
    errors.budget = `Trần chi phí không được vượt quá ${limits.max_cost_usd} USD/request.`;
  }
  if (fields.latency !== String(existing?.max_latency_ms ?? "") && Number(fields.latency) > limits.request_timeout_ms) {
    errors.latency = `Giới hạn độ trễ không được vượt quá ${limits.request_timeout_ms} ms.`;
  }
  return errors;
}

export function constraintsForSave(
  fields: ConstraintFields, existing: Constraints | null, removeQualityFloor = false,
): Constraints {
  return {
    max_cost_per_request_usd: fields.budget || null,
    max_latency_ms: fields.latency ? Number(fields.latency) : null,
    max_input_tokens: existing?.max_input_tokens ?? null,
    quality_floor: removeQualityFloor ? null : (existing?.quality_floor ?? null),
  };
}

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

export function routingConstraintsForSave(fields: RoutingConstraintFields, existing?: Constraints | null): Constraints {
  return {
    max_cost_per_request_usd: fields.budget.trim() || null,
    max_latency_ms: fields.latency.trim() ? Number(fields.latency) : null,
    max_input_tokens: fields.inputLimit.trim() ? Number(fields.inputLimit) : null,
    quality_floor: existing?.quality_floor ?? null,
  };
}

export function rulesForSave(
  defaultRoutes: RoutingRule[], savedRules: RoutingRule[], removeLegacyGroups = false,
): RoutingRule[] {
  if (removeLegacyGroups) return defaultRoutes;
  return [...defaultRoutes, ...savedRules.filter((rule) => rule.task_type !== "default")];
}
