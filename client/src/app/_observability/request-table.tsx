import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { EmptyState, StatusBadge } from "@/components/ui";
import { RequestCostTotal } from "@/components/RequestCost";
import type { RequestHistoryItem } from "@/lib/observability";
import { formatLatency, requestStatus, utcTime } from "./format";
import { tr } from "@/lib/i18n";

const statusTone = {
  success: "green",
  error: "red",
  cancelled: "gray",
} as const;

export function RequestTable({
  rows, label, requestHref, selectedId, compact = false,
}: {
  rows: RequestHistoryItem[];
  label: string;
  requestHref: (id: string) => string;
  selectedId?: string;
  compact?: boolean;
}) {
  if (!rows.length) {
    return (
      <EmptyState href="/playground" action={tr("Gửi thử trong Playground", "Try one in the Playground")}>
        {tr("Không có request trong phạm vi đã chọn.", "No requests in the selected scope.")}
      </EmptyState>
    );
  }

  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={label}>
      <table className={`min-w-full whitespace-nowrap text-left text-[13px] tabular-nums ${compact ? "[&_td]:px-2 [&_th]:px-2" : ""}`}>
        <thead>
          <tr className="border-b border-[var(--line)] bg-[var(--surface-subtle)] text-[11px] uppercase tracking-wider text-[var(--muted)]">
            <th scope="col" className="px-4 py-2.5 font-semibold">{tr("Thời điểm (UTC)", "Time (UTC)")}</th>
            <th scope="col" className="px-3 py-2.5 font-semibold">Request ID</th>
            <th scope="col" className="px-3 py-2.5 font-semibold">{tr("Ứng dụng", "Application")}</th>
            <th scope="col" className="px-3 py-2.5 font-semibold">Model</th>
            <th scope="col" className="px-3 py-2.5 font-semibold">{tr("Trạng thái", "Status")}</th>
            <th scope="col" className="px-3 py-2.5 text-right font-semibold">{tr("Chi phí", "Cost")}</th>
            <th scope="col" className="px-4 py-2.5 text-right font-semibold">{tr("Độ trễ", "Latency")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const active = row.id === selectedId;
            return (
              <tr
                key={row.id}
                data-active={active ? "" : undefined}
                className={`border-b border-[var(--line)] last:border-0 transition-colors hover:bg-[var(--soft)] ${active ? "bg-[var(--brand-soft)]" : ""}`}
              >
                <td className="px-4 py-2.5 text-xs text-[var(--muted)]">
                  <time dateTime={row.created_at}>{utcTime.format(new Date(row.created_at))}</time>
                </td>
                <th scope="row" className="px-3 py-2.5 font-mono text-xs font-semibold">
                  <Link
                    href={requestHref(row.id)}
                    scroll={false}
                    aria-current={active ? "true" : undefined}
                    className="inline-block max-w-44 truncate text-[var(--brand)] underline-offset-4 hover:underline"
                  >
                    <code>{row.id}</code>
                  </Link>
                </th>
                <td className="px-3 py-2.5 font-medium">
                  <ApplicationName id={row.application_id} />
                </td>
                <td className="px-3 py-2.5">
                  <ModelName id={row.routing?.actual_model ?? row.routing?.selected_model} />
                </td>
                <td className="px-3 py-2.5">
                  <div className="inline-flex items-center gap-1.5">
                    <StatusBadge tone={statusTone[row.status] ?? "gray"}>{requestStatus[row.status]}</StatusBadge>
                    {row.fallback_used && <StatusBadge tone="amber">{tr("Dự phòng", "Fallback")}</StatusBadge>}
                  </div>
                </td>
                <td className="px-3 py-2.5 text-right"><RequestCostTotal total={row.estimated_cost_usd} recorded={row.recorded_cost_usd} /></td>
                <td className="px-4 py-2.5 text-right font-medium">{formatLatency(row.latency_ms)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
