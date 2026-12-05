"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { tr } from "@/lib/i18n";
import {
  getTraceDiagnostics, requestTraceHref,
  type DiagnosticCounts, type DiagnosticGroup, type TraceDiagnosticReport,
} from "@/lib/observability";
import styles from "../_observability/dashboard.module.css";
import diagnosticsStyles from "./trace-diagnostics.module.css";

type Result = { key: string; report: TraceDiagnosticReport | null };

const utcTime = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", timeZone: "UTC",
});
const fraction = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });
const delta = new Intl.NumberFormat(undefined, { signDisplay: "exceptZero", maximumFractionDigits: 2 });

function groupStage(group: DiagnosticGroup) {
  if (group.category === "simulation") return tr("Mô phỏng", "Simulation");
  return {
    classifier: tr("Phân loại", "Classifier"),
    primary: tr("Lượt gọi đầu", "First attempt"),
    fallback: "Fallback",
    guardrail: tr("Kiểm tra an toàn", "Safety check"),
    unknown: tr("Chưa rõ vị trí", "Stage unknown"),
  }[group.stage];
}

function groupStatus(status: DiagnosticGroup["status"]) {
  return {
    increased: tr("Tăng lỗi", "Increase detected"),
    below_threshold: tr("Dưới ngưỡng", "Below threshold"),
    insufficient_sample: tr("Thiếu mẫu", "Insufficient sample"),
    incomplete_data: tr("Thiếu dữ liệu", "Incomplete data"),
  }[status];
}

function sample(counts: DiagnosticCounts) {
  return <>{counts.events}/{counts.denominator} {counts.rate !== null && <small>({fraction.format(counts.rate)})</small>}</>;
}

function DiagnosticsTable({ report }: { report: TraceDiagnosticReport }) {
  const names = useDisplayNames();
  return (
    <div className={styles.tableViewport} tabIndex={0} role="region"
      aria-label={tr("Các nhóm tín hiệu lỗi", "Diagnostic signal groups")}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">{tr("Tín hiệu và vị trí", "Signal and stage")}</th>
            <th scope="col">{tr("Hiện tại", "Current")}</th>
            <th scope="col">{tr("Kỳ trước", "Previous")}</th>
            <th scope="col">{tr("Request ảnh hưởng", "Affected requests")}</th>
            <th scope="col">{tr("Trạng thái", "Finding")}</th>
            <th scope="col">Trace</th>
          </tr>
        </thead>
        <tbody>
          {report.groups.map((group) => {
            const model = group.model_id ? names.model(group.model_id) : null;
            const provider = group.provider_name;
            const showProvider = provider && !model?.endsWith(` · ${provider}`);
            return (
              <tr key={JSON.stringify([group.category, group.stage, group.model_id, group.signal])}>
                <th scope="row">
                  {group.signal === "prompt_injection" ? "Prompt injection" : group.signal}
                  <br />
                  <small>
                    {groupStage(group)}
                    {showProvider && <> · {provider}</>}
                    {model && <> · <span title={group.model_id ?? undefined}>{model}</span></>}
                  </small>
                </th>
                <td>
                  {sample(group.current)}
                  <br /><small>{group.denominator_kind === "attempt" ? tr("lượt gọi", "calls") : "request"}</small>
                </td>
                <td>{sample(group.baseline)}</td>
                <td>
                  {group.affected_requests}
                  {group.recovered_requests > 0 && (
                    <><br /><small>{tr("Fallback cứu", "Recovered by fallback")} {group.recovered_requests}</small></>
                  )}
                </td>
                <td>
                  <span className={styles.status} data-status={group.status === "increased" ? "error" : undefined}>
                    {groupStatus(group.status)}
                  </span>
                  {group.delta_pp !== null && <><br /><small>{delta.format(group.delta_pp)} {tr("điểm %", "pp")}</small></>}
                </td>
                <td>
                  {group.trace_ids.length > 0 && (
                    <details className={diagnosticsStyles.links}>
                      <summary className={styles.textButton}>{tr("Xem trace", "View traces")} ({group.trace_ids.length})</summary>
                      <ul>
                        {group.trace_ids.map((id) => (
                          <li key={id}>
                            <Link prefetch={false} className={styles.requestLink} title={id}
                              href={requestTraceHref(id, { application_id: report.application_id })}>{id}</Link>
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function TraceDiagnosticsPanel({ token, applicationId, until }: {
  token: string;
  applicationId?: string;
  until?: string;
}) {
  const [windowHours, setWindowHours] = useState<1 | 24>(1);
  const [refresh, setRefresh] = useState(0);
  const [result, setResult] = useState<Result>();
  const key = JSON.stringify([token, applicationId, until, windowHours, refresh]);
  const current = result?.key === key ? result : undefined;
  const report = current?.report;

  useEffect(() => {
    if (!applicationId) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    const limit = until ? Date.parse(until) : Infinity;
    const end = new Date(Math.min(limit, Date.now())).toISOString();
    getTraceDiagnostics(token, { application_id: applicationId, end, window_hours: windowHours }, signal)
      .then((report) => {
        if (!controller.signal.aborted) setResult({ key, report });
      })
      .catch(() => {
        if (!controller.signal.aborted) setResult({ key, report: null });
      });
    return () => controller.abort();
  }, [applicationId, key, token, until, windowHours]);

  return (
    <section className={styles.panel} aria-labelledby="trace-diagnostics-heading">
      <header className={styles.panelHeading}>
        <h2 id="trace-diagnostics-heading">{tr("Khoanh vùng lỗi", "Trace diagnostics")}</h2>
        {applicationId && (
          <div className={diagnosticsStyles.actions}>
            <label className={styles.chartField}>
              {tr("Cửa sổ", "Window")}
              <select value={windowHours} onChange={(event) => setWindowHours(event.target.value === "24" ? 24 : 1)}>
                <option value={1}>{tr("1 giờ", "1 hour")}</option>
                <option value={24}>{tr("24 giờ", "24 hours")}</option>
              </select>
            </label>
            <button className={styles.textButton} onClick={() => setRefresh((previous) => previous + 1)}>
              {tr("Tải lại", "Reload")}
            </button>
          </div>
        )}
      </header>
      {!applicationId && <p className={styles.empty}>{tr("Chọn một ứng dụng để xem nhóm lỗi.", "Select one application to see diagnostic findings.")}</p>}
      {applicationId && !current && <p className={styles.empty} role="status">{tr("Đang đối chiếu trace…", "Comparing traces…")}</p>}
      {current?.report === null && <p className={styles.empty} role="alert">{tr("Không tải được báo cáo khoanh vùng lỗi.", "Could not load trace diagnostics.")}</p>}
      {report && (
        <>
          <p className={diagnosticsStyles.window}>
            {tr("So hai cửa sổ liền nhau, kết thúc", "Comparing adjacent windows ending")}{" "}
            <time dateTime={report.current.end}>{utcTime.format(new Date(report.current.end))} UTC</time>
            {" · "}{report.current.traces_read} / {report.baseline.traces_read} trace
            {" "}{tr("hiện tại / kỳ trước", "current / previous")}
          </p>
          {(!report.current.complete || !report.baseline.complete) && (
            <p className={diagnosticsStyles.window} role="status">
              {report.current.truncated || report.baseline.truncated
                ? tr("Đã chạm giới hạn 5.000 trace mỗi cửa sổ.", "The 5,000-trace limit per window was reached.")
                : tr("Có cửa sổ nằm ngoài phạm vi dữ liệu.", "A window falls outside the available data period.")}
            </p>
          )}
          {report.groups.length > 0
            ? <DiagnosticsTable report={report} />
            : <p className={styles.empty}>{report.current.traces_read || report.baseline.traces_read
                ? tr("Không có tín hiệu lỗi trong các trace đã đọc.", "No diagnostic signals in the traces read.")
                : tr("Chưa có trace trong hai cửa sổ.", "There are no traces in either window.")}</p>}
        </>
      )}
    </section>
  );
}
