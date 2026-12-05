import { tr } from "@/lib/i18n";
import type { AlertMetric, AlertUnit } from "@/lib/observability";
import { formatCost } from "../_observability/format";

export const alertLabels: Record<AlertMetric, string> = {
  get total_cost_usd() { return tr("Tổng chi phí", "Total cost"); },
  p95_latency_ms: "P95 latency",
};

const milliseconds = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 8 });
export const alertValue = (value: string, unit: AlertUnit) => unit === "USD"
  ? formatCost(value)
  : `${milliseconds.format(Number(value))} ms`;
