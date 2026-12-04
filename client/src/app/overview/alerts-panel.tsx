import { useEffect, useState } from "react";
import { ApplicationName } from "@/components/DisplayNames";
import { getAlerts, type Alert, type AlertFilters } from "@/lib/observability";
import { utcTime } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import { alertLabels, alertValue } from "./alert-labels";
import { ThresholdPanel } from "./threshold-panel";
import alertStyles from "./alerts.module.css";
import { tr } from "@/lib/i18n";

type AlertResult = { key: string } & ({ items: Alert[] } | { error: true });

function AlertList({ token, filters }: { token: string; filters: AlertFilters }) {
  const { application_id, from, to } = filters;
  const [result, setResult] = useState<AlertResult>();
  const [retry, setRetry] = useState(0);
  const key = JSON.stringify([token, application_id, from, to, retry]);

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    getAlerts(token, { application_id, from, to }, signal).then((items) => {
      if (!controller.signal.aborted) setResult({ key, items });
    }).catch(() => {
      if (!controller.signal.aborted) setResult({ key, error: true });
    });
    return () => controller.abort();
  }, [application_id, from, key, to, token]);

  const current = result?.key === key ? result : undefined;

  if (!current) return <p className={styles.empty} role="status">{tr("Đang tải cảnh báo…", "Loading alerts…")}</p>;
  if ("error" in current) {
    return <p className={styles.empty} role="alert">
      {tr("Không tải được cảnh báo.", "Could not load alerts.")}{" "}<button className={styles.textButton} onClick={() => setRetry((value) => value + 1)}>{tr("Tải lại", "Reload")}</button>
    </p>;
  }
  if (!current.items.length) return <p className={styles.empty}>{tr("Không có cảnh báo trong phạm vi đã chọn.", "No alerts in the selected scope.")}</p>;

  return (
    <div className={styles.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng cảnh báo Overview", "Overview alerts table")}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">{tr("Chỉ số", "Metric")}</th><th scope="col">{tr("Phạm vi", "Scope")}</th><th scope="col">{tr("Giá trị đo", "Measured value")}</th>
            <th scope="col">{tr("Ngưỡng lúc phát", "Threshold when raised")}</th><th scope="col">{tr("Cửa sổ (UTC)", "Window (UTC)")}</th><th scope="col">{tr("Phát lúc (UTC)", "Raised at (UTC)")}</th>
          </tr>
        </thead>
        <tbody>
          {current.items.map((item) => (
            <tr key={item.id}>
              <th scope="row">{alertLabels[item.metric]}</th>
              <td><ApplicationName id={item.application_id} /></td>
              <td className={alertStyles.exceeded}>{alertValue(item.measured_value, item.unit)}</td>
              <td>{alertValue(item.threshold, item.unit)}</td>
              <td>
                <time dateTime={item.window_start}>{utcTime.format(new Date(item.window_start))}</time>
                {" → "}
                <time dateTime={item.window_end}>{utcTime.format(new Date(item.window_end))}</time>
              </td>
              <td><time dateTime={item.created_at}>{utcTime.format(new Date(item.created_at))}</time></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function AlertsPanel({ token, isAdmin, filters, apps }: { token: string; isAdmin: boolean; filters: AlertFilters; apps: readonly string[] }) {
  return (
    <section id="overview-alerts" className={styles.panel} aria-labelledby="overview-alerts-heading">
      <div className={styles.panelHeading}><h2 id="overview-alerts-heading">{tr("Cảnh báo vượt ngưỡng", "Threshold alerts")}</h2></div>
      <AlertList token={token} filters={filters} />
      {isAdmin && <ThresholdPanel token={token} apps={apps} />}
    </section>
  );
}
