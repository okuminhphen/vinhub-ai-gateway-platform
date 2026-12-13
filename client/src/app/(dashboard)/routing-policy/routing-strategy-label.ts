import type { RoutingStrategy } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";

export function routingStrategyLabel(strategy: RoutingStrategy): string {
  switch (strategy) {
    case "balanced":
      return tr("Cân bằng", "Balanced");
    case "cost_optimized":
      return tr("Ưu tiên chi phí", "Prioritize cost");
    case "quality_optimized":
      return tr("Ưu tiên chất lượng", "Prioritize quality");
    case "latency_optimized":
      return tr("Ưu tiên độ trễ thấp", "Prioritize low latency");
    case "custom":
      return tr("Trọng số tùy chỉnh", "Custom weights");
  }
}
