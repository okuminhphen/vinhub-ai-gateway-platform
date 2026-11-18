import type { AlertMetric, AlertUnit } from "@/lib/observability";
import { formatCost } from "../_observability/format";

export const alertLabels: Record<AlertMetric, string> = {
  total_cost_usd: "Tổng chi phí",
  p95_latency_ms: "P95 latency",
};

const milliseconds = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 8 });
export const alertValue = (value: string, unit: AlertUnit) => unit === "USD"
  ? formatCost(value)
  : `${milliseconds.format(Number(value))} ms`;
