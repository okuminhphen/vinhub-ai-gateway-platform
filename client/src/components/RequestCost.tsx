import { formatCost, requestStatus } from "../app/_observability/format";
import type { CallCost } from "../lib/f02Api";
import { tr } from "../lib/i18n";

type PricedCall = Pick<CallCost, "estimated_cost_usd">;

export function RequestCostTotal({
  total, recorded, generation = [], classifier = [],
}: {
  total: string | null;
  recorded?: string | null;
  generation?: readonly PricedCall[];
  classifier?: readonly PricedCall[];
}) {
  if (total !== null) return <>{formatCost(total)}</>;

  const missingGeneration = generation.filter((call) => call.estimated_cost_usd === null).length;
  const missingClassifier = classifier.filter((call) => call.estimated_cost_usd === null).length;
  const missingLabel = "mt-0.5 block whitespace-normal text-xs font-normal text-[var(--muted)]";
  return <>
    {recorded != null && (
      <span>{formatCost(recorded)} <span className="text-xs font-normal text-[var(--muted)]">{tr("đã ghi nhận", "recorded")}</span></span>
    )}
    <span className={missingLabel}>{tr("Chưa đủ dữ liệu để tính tổng", "Incomplete cost data")}</span>
    {missingGeneration > 0 && <span className={missingLabel}>{tr(
      `${missingGeneration} lượt gọi model chưa có chi phí`,
      `${missingGeneration} model ${missingGeneration === 1 ? "call" : "calls"} missing cost`,
    )}</span>}
    {missingClassifier > 0 && <span className={missingLabel}>{tr(
      `${missingClassifier} lượt định tuyến chưa có chi phí`,
      `${missingClassifier} routing ${missingClassifier === 1 ? "call" : "calls"} missing cost`,
    )}</span>}
  </>;
}

export function CallCostValue({ call, showStatus = true }: { call: CallCost; showStatus?: boolean }) {
  const amount = call.estimated_cost_usd === null ? tr("Chưa ghi nhận", "Unreported") : formatCost(call.estimated_cost_usd);
  if (!showStatus || call.status === "success") return <>{amount}</>;
  return <>{amount} · {call.status === "timeout" ? tr("Hết thời gian chờ", "Timed out") : requestStatus[call.status]}</>;
}
