import { formatCost, requestStatus } from "../app/_observability/format";
import type { CallCost } from "../lib/f02Api";
import { StatusBadge } from "./ui";
import { tr } from "../lib/i18n";

type PricedCall = Pick<CallCost, "estimated_cost_usd">;

export function RequestCostTotal({
  total, generation, classifier,
}: {
  total: string | null;
  generation: readonly PricedCall[];
  classifier: readonly PricedCall[];
}) {
  if (total !== null) return <>{formatCost(total)}</>;

  const missingGeneration = generation.some((call) => call.estimated_cost_usd === null);
  const missingClassifier = classifier.some((call) => call.estimated_cost_usd === null);
  return <>
    {tr("Chưa có dữ liệu", "No data")}
    {(missingGeneration || missingClassifier) && (
      <span className="mt-1 flex flex-wrap justify-end gap-1">
        {missingGeneration && <StatusBadge tone="amber">{tr("Thiếu phí lượt sinh", "Missing generation cost")}</StatusBadge>}
        {missingClassifier && <StatusBadge tone="amber">{tr("Thiếu phí lượt phân loại", "Missing classification cost")}</StatusBadge>}
      </span>
    )}
  </>;
}

export function CallCostValue({ call, showStatus = true }: { call: CallCost; showStatus?: boolean }) {
  const amount = call.estimated_cost_usd === null ? "—" : formatCost(call.estimated_cost_usd);
  if (!showStatus || call.status === "success") return <>{amount}</>;
  return <>{amount} · {call.status === "timeout" ? tr("Hết thời gian chờ", "Timed out") : requestStatus[call.status]}</>;
}
