import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import type { RequestHistoryItem, TraceNames } from "@/lib/observability";
import { formatCost, formatLatency, requestStatus, utcTime } from "./format";
import styles from "./dashboard.module.css";
import { tr } from "@/lib/i18n";
import { EmptyState } from "@/components/ui";

export function RequestTable({
  rows, names, label, requestHref, selectedId, compact = false,
}: {
  rows: RequestHistoryItem[];
  names?: TraceNames;
  label: string;
  requestHref: (id: string) => string;
  selectedId?: string;
  compact?: boolean;
}) {
  if (!rows.length) return <EmptyState href="/playground" action={tr("Gửi thử trong Playground", "Try one in the Playground")}>{tr("Không có request trong phạm vi đã chọn.", "No requests in the selected scope.")}</EmptyState>;
  return (
    <div className={styles.tableViewport} tabIndex={0} role="region" aria-label={label}>
      <table className={compact ? `${styles.table} ${styles.compactTable}` : styles.table}>
        <thead>
          <tr>
            <th scope="col">{tr("Thời điểm (UTC)", "Time (UTC)")}</th><th scope="col">Request ID</th><th scope="col">{tr("Ứng dụng", "Application")}</th>
            <th scope="col">Model</th>
            <th scope="col">{tr("Trạng thái", "Status")}</th>
            {!compact && <th scope="col" className={styles.numeric}>{tr("Chi phí", "Cost")}</th>}
            <th scope="col" className={styles.numeric}>{tr("Độ trễ", "Latency")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id} data-active={row.id === selectedId ? "" : undefined}>
              <td><time dateTime={row.created_at}>{utcTime.format(new Date(row.created_at))}</time></td>
              <th scope="row">
                <Link href={requestHref(row.id)} scroll={false} className={styles.requestLink}
                  aria-current={row.id === selectedId ? "true" : undefined}>
                  <code>{row.id}</code>
                </Link>
              </th>
              <td><ApplicationName id={row.application_id} traceNames={names?.applications} /></td>
              <td><ModelName id={row.routing?.actual_model ?? row.routing?.selected_model} traceNames={names?.models} /></td>
              <td>
                <span className={styles.status} data-status={row.status}>{requestStatus[row.status]}</span>
                {row.fallback_used && <span className={styles.fallback}>{tr("Dự phòng", "Fallback")}</span>}
              </td>
              {!compact && <td className={styles.numeric}>{formatCost(row.estimated_cost_usd)}</td>}
              <td className={styles.numeric}>{formatLatency(row.latency_ms)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
