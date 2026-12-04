import { useEffect, useState, type FormEvent } from "react";
import { ApplicationName, useDisplayNames } from "@/components/DisplayNames";
import {
  createAlertThreshold, getAlertThresholds, ObservabilityHttpError, updateAlertThreshold,
  type AlertMetric, type AlertThreshold, type AlertThresholdInput, type AlertThresholdPatch,
} from "@/lib/observability";
import styles from "../_observability/dashboard.module.css";
import { alertLabels, alertValue } from "./alert-labels";
import alertStyles from "./alerts.module.css";
import { tr } from "@/lib/i18n";

function ThresholdForm({
  apps, editing, busy, save, cancel,
}: {
  apps: readonly string[];
  editing: AlertThreshold | undefined;
  busy: boolean;
  save: (values: AlertThresholdInput) => Promise<boolean>;
  cancel: () => void;
}) {
  const names = useDisplayNames();
  const [metric, setMetric] = useState<AlertMetric>(editing?.metric ?? "total_cost_usd");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const saved = await save({
      metric,
      application_id: editing?.application_id ?? (String(values.get("scope") ?? "") || null),
      threshold: String(values.get("threshold")),
      window_hours: values.get("window") === "24" ? 24 : 1,
    });
    if (saved && !editing) form.reset();
  }

  return (
    <form onSubmit={submit} aria-label={editing ? tr("Sửa ngưỡng", "Edit threshold") : tr("Thêm ngưỡng", "Add threshold")}>
      <fieldset className={alertStyles.ruleForm} disabled={busy}>
        <legend>{editing ? tr("Sửa ngưỡng", "Edit threshold") : tr("Thêm ngưỡng", "Add threshold")}</legend>
        {editing ? (
          <p className={alertStyles.ruleScope}>{alertLabels[editing.metric]} · <ApplicationName id={editing.application_id} /></p>
        ) : (
          <>
            <label className={styles.field}>
              {tr("Chỉ số", "Metric")}{" "}
              <select name="metric" value={metric} onChange={(event) => setMetric(
                event.target.value === "p95_latency_ms" ? "p95_latency_ms" : "total_cost_usd",
              )}>
                <option value="total_cost_usd">{tr("Tổng chi phí", "Total cost")}</option>
                <option value="p95_latency_ms">P95 latency</option>
              </select>
            </label>
            <label className={styles.field}>
              {tr("Phạm vi ngưỡng", "Threshold scope")}{" "}
              <select name="scope">
                <option value="">{tr("Toàn hệ thống", "Whole system")}</option>
                {apps.map((app) => <option key={app} value={app}>{names.app(app)}</option>)}
              </select>
            </label>
          </>
        )}
        <label className={styles.field}>
          {tr("Ngưỡng (", "Threshold (")}{metric === "total_cost_usd" ? "USD" : "ms"})
          <input name="threshold" type="number" min="0.00000001" step="any" required defaultValue={editing?.threshold} />
        </label>
        <label className={styles.field}>
          {tr("Cửa sổ đo", "Measurement window")}{" "}
          <select name="window" defaultValue={editing?.window_hours ?? 1}>
            <option value={1}>{tr("1 giờ", "1 hour")}</option><option value={24}>{tr("24 giờ", "24 hours")}</option>
          </select>
        </label>
        <div className={alertStyles.actions}>
          <button type="submit" className="button button-primary">{editing ? tr("Lưu thay đổi", "Save changes") : tr("Tạo ngưỡng", "Create threshold")}</button>
          {editing && <button type="button" className="button button-secondary" onClick={cancel}>{tr("Hủy sửa", "Cancel editing")}</button>}
        </div>
      </fieldset>
    </form>
  );
}

export function ThresholdPanel({ token, apps }: { token: string; apps: readonly string[] }) {
  const names = useDisplayNames();
  const [rules, setRules] = useState<AlertThreshold[]>();
  const [loadError, setLoadError] = useState(false);
  const [reload, setReload] = useState(0);
  const [editing, setEditing] = useState<AlertThreshold>();
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ text: string; error?: true }>();

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    getAlertThresholds(token, signal).then((items) => {
      if (!controller.signal.aborted) setRules(items);
    }).catch(() => {
      if (!controller.signal.aborted) setLoadError(true);
    });
    return () => controller.abort();
  }, [reload, token]);

  async function save(id: string | undefined, body: AlertThresholdInput | AlertThresholdPatch) {
    setFeedback(undefined);
    setBusy(true);
    try {
      const signal = AbortSignal.timeout(15_000);
      const result = "metric" in body
        ? await createAlertThreshold(token, body, signal)
        : await updateAlertThreshold(token, id ?? "", body, signal);
      setRules((current) => id
        ? current?.map((rule) => rule.id === result.id ? result : rule)
        : [...(current ?? []), result]);
      if (editing?.id === id) setEditing(undefined);
      setFeedback({ text: id ? tr("Đã cập nhật ngưỡng.", "Threshold updated.") : tr("Đã tạo ngưỡng.", "Threshold created.") });
      return true;
    } catch (error) {
      setFeedback({
        text: error instanceof ObservabilityHttpError && error.status === 422
          ? tr("Nhập ngưỡng dương với tối đa 8 chữ số thập phân.", "Enter a positive threshold with at most 8 decimal places.")
          : tr("Không xác nhận được thao tác. Hãy tải lại trước khi thử lại.", "Could not confirm the action. Reload before trying again."),
        error: true,
      });
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className={alertStyles.management}>
      <summary className={styles.disclosure}>{tr("Quản lý ngưỡng cảnh báo", "Manage alert thresholds")}</summary>
      <div className={alertStyles.managementBody}>
        <p className={alertStyles.hint}>{tr("Mỗi cửa sổ dùng ngưỡng có hiệu lực lúc cửa sổ bắt đầu.", "Each window uses the threshold in effect when it started.")}</p>
        {loadError && <p role="alert" className={alertStyles.hint}>
          {tr("Không tải được ngưỡng.", "Could not load thresholds.")}{" "}<button className={styles.textButton} onClick={() => {
            setLoadError(false);
            setReload((value) => value + 1);
          }}>{tr("Tải lại", "Reload")}</button>
        </p>}
        {!loadError && !rules && <p role="status" className={alertStyles.hint}>{tr("Đang tải ngưỡng…", "Loading thresholds…")}</p>}
        {rules && (
          <>
            <ThresholdForm key={editing?.id ?? "create"} apps={apps} editing={editing} busy={busy}
              save={(values) => editing
                ? save(editing.id, { threshold: values.threshold, window_hours: values.window_hours })
                : save(undefined, values)}
              cancel={() => setEditing(undefined)} />
            {feedback && <p role={feedback.error ? "alert" : "status"} className={alertStyles.feedback}>{feedback.text}</p>}
            {rules.length ? (
              <div className={styles.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng ngưỡng cảnh báo", "Alert thresholds table")}>
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th scope="col">{tr("Chỉ số", "Metric")}</th><th scope="col">{tr("Phạm vi", "Scope")}</th><th scope="col">{tr("Ngưỡng", "Threshold")}</th>
                      <th scope="col">{tr("Cửa sổ", "Window")}</th><th scope="col">{tr("Trạng thái", "Status")}</th><th scope="col">{tr("Phiên bản", "Version")}</th>
                      <th scope="col">{tr("Thao tác", "Actions")}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((rule) => {
                      const scope = rule.application_id ? names.app(rule.application_id) : tr("Toàn hệ thống", "Whole system");
                      const label = `${alertLabels[rule.metric]} · ${scope}`;
                      return (
                        <tr key={rule.id}>
                          <th scope="row">{alertLabels[rule.metric]}</th>
                          <td><ApplicationName id={rule.application_id} /></td><td>{alertValue(rule.threshold, rule.unit)}</td>
                          <td>{rule.window_hours}{" "}{tr("giờ", "hours")}</td><td>{rule.enabled ? tr("Đang bật", "Enabled") : tr("Đã tắt", "Disabled")}</td>
                          <td>v{rule.version}</td>
                          <td>
                            <div className={alertStyles.rowActions}>
                              <button type="button" className={styles.textButton} disabled={busy}
                                aria-label={tr(`Sửa ${label}`, `Edit ${label}`)} onClick={() => setEditing(rule)}>{tr("Sửa", "Edit")}</button>
                              <button type="button" className={styles.textButton} disabled={busy}
                                aria-label={tr(`${rule.enabled ? "Tắt" : "Bật"} ${label}`, `${rule.enabled ? "Disable" : "Enable"} ${label}`)}
                                onClick={() => void save(rule.id, { enabled: !rule.enabled })}>
                                {rule.enabled ? tr("Tắt", "Disable") : tr("Bật", "Enable")}
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : <p className={alertStyles.hint}>{tr("Chưa có ngưỡng cảnh báo.", "No alert thresholds yet.")}</p>}
          </>
        )}
      </div>
    </details>
  );
}
