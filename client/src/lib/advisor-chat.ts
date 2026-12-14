import type { ChatOutcome } from "./policy-optimization";
import type { SmartRoutingObjective } from "./f03Api";

export function policyVersionHref(policyId: string, version: string): string {
  return `/routing-policy?${new URLSearchParams({ policy_id: policyId, policy_version: version })}`;
}

export function routingWeights(objective: SmartRoutingObjective): number[] {
  switch (objective.strategy) {
    case "balanced": return [0.70, 0.20, 0.10];
    case "cost_optimized": return [0.30, 0.55, 0.15];
    case "latency_optimized": return [0.30, 0.15, 0.55];
    case "quality_optimized": return [0.75, 0.15, 0.10];
    case "custom": {
      const values = [objective.suitability_weight, objective.cost_weight, objective.latency_weight];
      const total = values.reduce((sum, weight) => sum + weight, 0);
      return values.map((weight) => weight / total);
    }
  }
}

const badges: Partial<Record<ChatOutcome, { label: string; english: string; tone: "gray" | "amber" | "red" }>> = {
  no_signal: { label: "Chưa đủ bằng chứng", english: "Insufficient evidence", tone: "gray" },
  blocked: { label: "Đang vướng điều kiện", english: "Requirements not met", tone: "amber" },
  no_tool: { label: "Chưa đọc được dữ liệu", english: "Data unavailable", tone: "red" },
  tool_error: { label: "Lỗi công cụ", english: "Tool error", tone: "red" },
  model_unavailable: { label: "Model không khả dụng", english: "Model unavailable", tone: "red" },
};

export function chatOutcomeBadge(
  outcome: ChatOutcome | null | undefined,
  translate: (vi: string, en: string) => string = (vi) => vi,
) {
  const badge = outcome && badges[outcome];
  return badge ? { label: translate(badge.label, badge.english), tone: badge.tone } : undefined;
}
