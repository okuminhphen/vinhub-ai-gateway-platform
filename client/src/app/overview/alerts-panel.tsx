import { useEffect, useState } from "react";
import { advisorApi, type Delivery, type Destination } from "@/lib/policy-optimization";
import { ApplicationName } from "@/components/DisplayNames";
import { getAlerts, type Alert, type AlertFilters } from "@/lib/observability";
import { utcTime } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import { alertLabels, alertValue } from "./alert-labels";
import { ThresholdPanel } from "./threshold-panel";
import alertStyles from "./alerts.module.css";
import { tr } from "@/lib/i18n";

type AlertResult = { key: string } & ({ items: Alert[] } | { error: true });

const deliveryLabels = {
  get pending() { return tr("Chờ gửi", "Pending"); },
  get sending() { return tr("Đang gửi", "Sending"); },
  get sent() { return tr("Đã gửi", "Sent"); },
  get retry_wait() { return tr("Chờ thử lại", "Waiting to retry"); },
  get failed() { return tr("Gửi thất bại", "Failed to send"); },
  get ambiguous() { return tr("Chưa xác nhận đã gửi", "Delivery not confirmed"); },
};

function AlertList({ token, filters, deliveries }: { token: string; filters: AlertFilters; deliveries?: Delivery[] }) {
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
            {deliveries && <th scope="col">{tr("Gửi cảnh báo", "Delivery")}</th>}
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
              {deliveries && <td>{deliveries.some((delivery) => delivery.alert_id === item.id)
                ? deliveries.filter((delivery) => delivery.alert_id === item.id).map((delivery, index) =>
                  <div key={index}>{delivery.channel === "email" ? "Email" : "Slack"} · {deliveryLabels[delivery.status]}
                    {delivery.error_code && <small> ({delivery.error_code})</small>}</div>)
                : "—"}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AppDeliveries({ token, filters, app }: { token: string; filters: AlertFilters; app: string }) {
  const [result, setResult] = useState<{ deliveries: Delivery[]; destinations: Destination[] }>();
  const [error, setError] = useState(false);
  const [attempt, retry] = useState(0);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    let alive = true;
    Promise.all([advisorApi.deliveries(app), advisorApi.destinations(app)]).then(([deliveries, destinations]) => {
      if (alive) setResult({ deliveries: deliveries.items, destinations: destinations.items });
    }).catch(() => { if (alive) setError(true); });
    return () => { alive = false; };
  }, [app, attempt, token]);

  async function toggle(value: Destination) {
    setSaving(true);
    setError(false);
    try {
      const updated = await advisorApi.setDestination(app, { ...value, enabled: !value.enabled });
      setResult((previous) => previous && ({ ...previous, destinations: previous.destinations.map((item) =>
        item.channel === updated.channel && item.destination_ref === updated.destination_ref ? updated : item) }));
    } catch {
      setError(true);
    } finally {
      setSaving(false);
    }
  }

  return <>
    <AlertList token={token} filters={filters} deliveries={result?.deliveries} />
    {result && <details className="p-3">
      <summary className="cursor-pointer">{tr("Kênh gửi của ứng dụng", "Application delivery channels")}</summary>
      {result.destinations.length ? result.destinations.map((item) =>
        <label key={`${item.channel}:${item.destination_ref}`} className="mt-2 block">
          <input type="checkbox" checked={item.enabled} disabled={saving} onChange={() => void toggle(item)} />
          {" "}{item.channel === "email" ? "Email" : "Slack"} · {item.destination_ref}
        </label>) : <p className="mt-2 text-sm">{tr("Máy chủ chưa cấu hình kênh gửi.", "No delivery channel is configured on the server.")}</p>}
    </details>}
    {error && <p className={styles.empty} role="alert">{tr("Không tải hoặc cập nhật được kênh gửi.", "Could not load or update the delivery channels.")}{" "}
      <button className={styles.textButton} onClick={() => { setError(false); retry((n) => n + 1); }}>{tr("Tải lại", "Reload")}</button>
    </p>}
  </>;
}

export function AlertsPanel({ token, isAdmin, filters, apps, missingCosts }: { token: string; isAdmin: boolean; filters: AlertFilters; apps: readonly string[]; missingCosts: number }) {
  return (
    <section id="overview-alerts" className={styles.panel} aria-labelledby="overview-alerts-heading">
      <div className={styles.panelHeading}><h2 id="overview-alerts-heading">{tr("Cảnh báo vượt ngưỡng", "Threshold alerts")}</h2></div>
      {missingCosts > 0 && <p className={styles.empty}>{tr(`${missingCosts} request chưa có chi phí trong phạm vi đang xem.`, `${missingCosts} requests in this scope have no cost yet.`)}</p>}
      {isAdmin && filters.application_id
        ? <AppDeliveries key={filters.application_id} token={token} filters={filters} app={filters.application_id} />
        : <AlertList token={token} filters={filters} />}
      {isAdmin && <ThresholdPanel token={token} apps={apps} />}
    </section>
  );
}
