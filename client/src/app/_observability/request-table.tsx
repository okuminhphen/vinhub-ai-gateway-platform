import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import type { RequestHistoryItem } from "@/lib/observability";
import { formatCost, formatLatency, requestStatus, utcTime } from "./format";
import styles from "./dashboard.module.css";

export function RequestTable({
  rows, label, requestHref, selectedId, compact = false,
}: {
  rows: RequestHistoryItem[];
  label: string;
  requestHref: (id: string) => string;
  selectedId?: string;
  compact?: boolean;
}) {
  if (!rows.length) return <p className={styles.empty}>Không có request trong phạm vi đã chọn.</p>;
  return (
    <div className={styles.tableViewport} tabIndex={0} role="region" aria-label={label}>
      <table className={compact ? `${styles.table} ${styles.compactTable}` : styles.table}>
        <thead>
          <tr>
            <th scope="col">Thời điểm (UTC)</th><th scope="col">Request ID</th><th scope="col">Ứng dụng</th>
            <th scope="col">Model</th>
            <th scope="col">Trạng thái</th>
            {!compact && <th scope="col" className={styles.numeric}>Chi phí</th>}
            <th scope="col" className={styles.numeric}>Latency</th>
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
              <td><ApplicationName id={row.application_id} /></td>
              <td><ModelName id={row.routing?.actual_model ?? row.routing?.selected_model} /></td>
              <td>
                <span className={styles.status} data-status={row.status}>{requestStatus[row.status]}</span>
                {row.fallback_used && <span className={styles.fallback}>Fallback</span>}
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
