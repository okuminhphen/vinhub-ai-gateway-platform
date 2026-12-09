import { useEffect, useState } from "react";
import { getG3Metrics, type G3MetricsReport, type G3Strategy } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { decimals, formatCost, formatRate } from "../_observability/format";
import styles from "./evaluation.module.css";
import { errorMessage } from "./use-run-history";

const strategyName: Record<G3Strategy, string> = {
  fixed_cheap: "Always Cheap",
  fixed_strong: "Always Strong",
  rules_only: "Rules-only",
  router_current: "Router hiện tại",
  router_v2: "Router v2",
};

const statusName: Record<G3MetricsReport["status"], string> = {
  pending: "Chưa có số đo live",
  partial: "Đã đo một phần",
  completed: "Đã chạy đủ chiến lược",
};

function targetStatus(passed: boolean | null) {
  return passed === null ? "Chưa xác định" : passed ? "Đạt" : "Không đạt";
}

export function G3Metrics({ token }: { token: string }) {
  const [revision, setRevision] = useState(0);
  const [result, setResult] = useState<{ revision: number; report?: G3MetricsReport; error?: string }>();
  const reading = result?.revision !== revision;
  const report = reading ? undefined : result.report;

  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    void getG3Metrics(token, signal).then((report) => {
      if (!controller.signal.aborted) setResult({ revision, report });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setResult({ revision, error: errorMessage(error) });
    });
    return () => controller.abort();
  }, [revision, token]);

  return <section id="evaluation-metrics" className={dashboard.panel} aria-labelledby="g3-metrics-heading">
    <div className={dashboard.panelHeading}>
      <h2 id="g3-metrics-heading">Evaluation Metrics</h2>
      <button className={dashboard.textButton} type="button" disabled={reading}
        onClick={() => setRevision((current) => current + 1)}>Tải lại B3</button>
    </div>
    {reading && <p className={styles.body} role="status">Đang tải báo cáo B3…</p>}
    {!reading && result.error && <p className={styles.body} role="alert">{result.error}</p>}
    {report && <>
      <div className={styles.body}>
        <p className={styles.muted} role="status">B3 · {report.expected_cases} ca held-out · {statusName[report.status]}</p>
      </div>
      <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label="Bảng so sánh năm chiến lược B3">
        <table className={dashboard.table}>
          <thead><tr>
            <th scope="col">Chiến lược</th><th scope="col">Số đúng / {report.expected_cases}</th>
            <th scope="col">Tổng phí</th><th scope="col">Giữ điểm vs Strong</th>
            <th scope="col">Tiết kiệm vs Strong</th><th scope="col">p50 / p95 (ms)</th><th scope="col">Fallback</th>
          </tr></thead>
          <tbody>{report.rows.map((row) => <tr key={row.strategy} data-active={row.strategy === "router_v2" || undefined}>
            <th scope="row">{strategyName[row.strategy]}</th>
            <td>{row.correct === null ? "—" : `${row.correct}/${report.expected_cases}`}
              {row.completed_cases > 0 && row.completed_cases < report.expected_cases &&
                <><br /><small>Đã chạy {row.completed_cases}/{report.expected_cases}</small></>}</td>
            <td>{row.total_cost_usd === null ? "—" : formatCost(row.total_cost_usd)}
              {row.total_cost_cases > 0 && row.total_cost_cases < report.expected_cases &&
                <><br /><small>{row.total_cost_cases}/{report.expected_cases} ca có phí</small></>}</td>
            <td>{row.quality_retention === null ? "—" : formatRate(row.quality_retention)}</td>
            <td>{row.savings === null ? "—" : formatRate(row.savings)}</td>
            <td>{row.p50_ms === null && row.p95_ms === null ? "—"
              : [row.p50_ms, row.p95_ms].map((ms) => ms === null ? "—" : decimals.format(ms)).join(" / ")}
              {row.latency_cases > 0 && row.latency_cases < report.expected_cases &&
                <><br /><small>{row.latency_cases}/{report.expected_cases} ca có độ trễ</small></>}</td>
            <td>{row.fallback_rate === null ? "—" : formatRate(row.fallback_rate)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <dl className={`${styles.body} ${styles.versions}`}>
        <div><dt>Giữ ít nhất {formatRate(report.quality_threshold)} điểm Strong</dt><dd>{targetStatus(report.quality_pass)}</dd></div>
        <div><dt>Tiết kiệm ít nhất {formatRate(report.savings_threshold)}</dt><dd>{targetStatus(report.cost_pass)}</dd></div>
        <div><dt>Router v2</dt><dd>{report.verdict === "pass" ? "Đạt cả hai ngưỡng"
          : report.verdict === "fail" ? "Không đạt mục tiêu" : "Chưa đủ dữ liệu kết luận"}</dd></div>
      </dl>
    </>}
  </section>;
}
