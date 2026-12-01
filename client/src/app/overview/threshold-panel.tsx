import { useEffect, useState, type FormEvent } from "react";
import { ApplicationName, useDisplayNames } from "@/components/DisplayNames";
import {
  createAlertThreshold, getAlertThresholds, ObservabilityHttpError, updateAlertThreshold,
  type AlertMetric, type AlertThreshold, type AlertThresholdInput, type AlertThresholdPatch,
} from "@/lib/observability";
import styles from "../_observability/dashboard.module.css";
import { alertLabels, alertValue } from "./alert-labels";
import alertStyles from "./alerts.module.css";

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
    <form onSubmit={submit} aria-label={editing ? "Sửa ngưỡng" : "Thêm ngưỡng"}>
      <fieldset className={alertStyles.ruleForm} disabled={busy}>
        <legend>{editing ? "Sửa ngưỡng" : "Thêm ngưỡng"}</legend>
        {editing ? (
          <p className={alertStyles.ruleScope}>{alertLabels[editing.metric]} · <ApplicationName id={editing.application_id} /></p>
        ) : (
          <>
            <label className={styles.field}>
              Chỉ số
              <select name="metric" value={metric} onChange={(event) => setMetric(
                event.target.value === "p95_latency_ms" ? "p95_latency_ms" : "total_cost_usd",
              )}>
                <option value="total_cost_usd">Tổng chi phí</option>
                <option value="p95_latency_ms">P95 latency</option>
              </select>
            </label>
            <label className={styles.field}>
              Phạm vi ngưỡng
              <select name="scope">
                <option value="">Toàn hệ thống</option>
                {apps.map((app) => <option key={app} value={app}>{names.app(app)}</option>)}
              </select>
            </label>
          </>
        )}
        <label className={styles.field}>
          Ngưỡng ({metric === "total_cost_usd" ? "USD" : "ms"})
          <input name="threshold" type="number" min="0.00000001" step="any" required defaultValue={editing?.threshold} />
        </label>
        <label className={styles.field}>
          Cửa sổ đo
          <select name="window" defaultValue={editing?.window_hours ?? 1}>
            <option value={1}>1 giờ</option><option value={24}>24 giờ</option>
          </select>
        </label>
        <div className={alertStyles.actions}>
          <button type="submit" className="button button-primary">{editing ? "Lưu thay đổi" : "Tạo ngưỡng"}</button>
          {editing && <button type="button" className="button button-secondary" onClick={cancel}>Hủy sửa</button>}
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
      setFeedback({ text: id ? "Đã cập nhật ngưỡng." : "Đã tạo ngưỡng." });
      return true;
    } catch (error) {
      setFeedback({
        text: error instanceof ObservabilityHttpError && error.status === 422
          ? "Nhập ngưỡng dương với tối đa 8 chữ số thập phân."
          : "Không xác nhận được thao tác. Hãy tải lại trước khi thử lại.",
        error: true,
      });
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <details className={alertStyles.management}>
      <summary className={styles.disclosure}>Quản lý ngưỡng cảnh báo</summary>
      <div className={alertStyles.managementBody}>
        <p className={alertStyles.hint}>Mỗi cửa sổ dùng ngưỡng có hiệu lực lúc cửa sổ bắt đầu.</p>
        {loadError && <p role="alert" className={alertStyles.hint}>
          Không tải được ngưỡng. <button className={styles.textButton} onClick={() => {
            setLoadError(false);
            setReload((value) => value + 1);
          }}>Tải lại</button>
        </p>}
        {!loadError && !rules && <p role="status" className={alertStyles.hint}>Đang tải ngưỡng…</p>}
        {rules && (
          <>
            <ThresholdForm key={editing?.id ?? "create"} apps={apps} editing={editing} busy={busy}
              save={(values) => editing
                ? save(editing.id, { threshold: values.threshold, window_hours: values.window_hours })
                : save(undefined, values)}
              cancel={() => setEditing(undefined)} />
            {feedback && <p role={feedback.error ? "alert" : "status"} className={alertStyles.feedback}>{feedback.text}</p>}
            {rules.length ? (
              <div className={styles.tableViewport} tabIndex={0} role="region" aria-label="Bảng ngưỡng cảnh báo">
                <table className={styles.table}>
                  <thead>
                    <tr>
                      <th scope="col">Chỉ số</th><th scope="col">Phạm vi</th><th scope="col">Ngưỡng</th>
                      <th scope="col">Cửa sổ</th><th scope="col">Trạng thái</th><th scope="col">Phiên bản</th>
                      <th scope="col">Thao tác</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rules.map((rule) => {
                      const scope = rule.application_id ? names.app(rule.application_id) : "Toàn hệ thống";
                      const label = `${alertLabels[rule.metric]} · ${scope}`;
                      return (
                        <tr key={rule.id}>
                          <th scope="row">{alertLabels[rule.metric]}</th>
                          <td><ApplicationName id={rule.application_id} /></td><td>{alertValue(rule.threshold, rule.unit)}</td>
                          <td>{rule.window_hours} giờ</td><td>{rule.enabled ? "Đang bật" : "Đã tắt"}</td>
                          <td>v{rule.version}</td>
                          <td>
                            <div className={alertStyles.rowActions}>
                              <button type="button" className={styles.textButton} disabled={busy}
                                aria-label={`Sửa ${label}`} onClick={() => setEditing(rule)}>Sửa</button>
                              <button type="button" className={styles.textButton} disabled={busy}
                                aria-label={`${rule.enabled ? "Tắt" : "Bật"} ${label}`}
                                onClick={() => void save(rule.id, { enabled: !rule.enabled })}>
                                {rule.enabled ? "Tắt" : "Bật"}
                              </button>
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            ) : <p className={alertStyles.hint}>Chưa có ngưỡng cảnh báo.</p>}
          </>
        )}
      </div>
    </details>
  );
}
