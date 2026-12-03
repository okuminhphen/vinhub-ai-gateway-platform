import type { CaseReference, EvaluationReport, GateEvidence, GateCheck, ReportProjection, StrategySummary } from "@/lib/evaluations";
import { ModelName, PolicyName } from "@/components/DisplayNames";
import dashboard from "../_observability/dashboard.module.css";
import { formatCost, formatLatency, formatRate, utcTime } from "../_observability/format";
import { formatQuality, gateStatus, strategyName } from "./evaluation-format";
import styles from "./evaluation.module.css";

export function ReportVersions({ report }: { report: EvaluationReport }) {
  return <section className={dashboard.panel} aria-label="Phiên bản của báo cáo">
    <div className={dashboard.panelHeading}><h2>Phiên bản của báo cáo</h2><span>{utcTime.format(new Date(report.completed_at))} UTC</span></div>
    <dl className={`${styles.body} ${styles.versions}`}>
      <div><dt>Dataset</dt><dd>{report.dataset_id}/{report.dataset_version}</dd></div>
      <div><dt>Baseline</dt><dd><ModelName id={report.baseline.baseline_model_id} /></dd></div>
      <div><dt>Candidate</dt><dd><PolicyName version={report.policy_version} /></dd></div>
      <div><dt>Rubric</dt><dd>{report.rubric_version}</dd></div>
      {report.criteria_version && <div><dt>Tiêu chí</dt><dd>{report.criteria_version}</dd></div>}
      <div><dt>Nguồn</dt><dd>{report.execution_mode === "fixture" ? "Dữ liệu mẫu (fixture)" : report.execution_mode}</dd></div>
    </dl>
  </section>;
}

function gateValue(value: string | null, unit: GateCheck["unit"]) {
  if (unit === "ms") return formatLatency(value === null ? null : Number(value));
  if (unit === "usd") return formatCost(value);
  if (unit === "ratio") return formatRate(value === null ? null : Number(value));
  return formatQuality(value);
}

const comparison = { ge: "≥", le: "≤", eq: "=" } as const;
const gateMetricLabel: Record<GateCheck["metric"], string> = {
  quality_score: "Điểm chất lượng",
  quality_delta: "Chênh lệch chất lượng so với baseline",
  total_cost_usd: "Tổng chi phí",
  p95_latency_ms: "Độ trễ p95",
  success_rate: "Tỷ lệ thành công",
  safety_violations: "Vi phạm an toàn",
};

export function GateChecksTable({ checks }: { checks: GateCheck[] }) {
  return <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label="Các tiêu chí hồi quy">
    <table className={dashboard.table}>
      <thead><tr><th scope="col">Chỉ số</th><th scope="col">Giá trị</th><th scope="col">Ngưỡng</th><th scope="col">Độ phủ</th><th scope="col">Kết luận</th></tr></thead>
      <tbody>{checks.map((check) => <tr key={check.metric}>
        <th scope="row">{gateMetricLabel[check.metric]}</th><td>{gateValue(check.value, check.unit)}</td>
        <td>{comparison[check.comparator]} {gateValue(check.threshold, check.unit)}</td>
        <td>{check.available}/{check.expected}</td><td>{gateStatus[check.status]}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function GatePanel({ evidence }: { evidence: GateEvidence }) {
  const { regression, binding } = evidence;
  return <section className={`${dashboard.panel} ${regression.status !== "pass" ? styles.warning : ""}`} aria-label="Regression gate">
    <div className={dashboard.panelHeading}>
      <h2>Regression gate</h2>
      <span className={dashboard.status} data-status={regression.status === "fail" ? "error" : regression.status === "pass" ? "success" : undefined}>{gateStatus[regression.status]}</span>
    </div>
    <div className={styles.body}>
      <p className={styles.muted}>{binding.dataset_version} · {binding.criteria_version ?? "N/A"}</p>
      {!evidence.eligible_for_production && <p className={styles.muted}>Bằng chứng chỉ dùng để đánh giá trong môi trường mẫu.</p>}
      <details className={styles.flush}>
        <summary>Xem {regression.checks.length} tiêu chí</summary>
        <GateChecksTable checks={regression.checks} />
      </details>
    </div>
  </section>;
}

const metrics = [
  { label: "Quality", value: (row: StrategySummary) => formatQuality(row.quality_score), meta: (row: StrategySummary) => `${row.coverage.quality.available}/${row.coverage.quality.expected} · ${row.source.quality}` },
  { label: "Chi phí", value: (row: StrategySummary) => formatCost(row.total_cost_usd), meta: (row: StrategySummary) => `${row.coverage.cost.available}/${row.coverage.cost.expected} cặp · ${row.coverage.cost_calls.available}/${row.coverage.cost_calls.expected} lượt gọi` },
  { label: "Latency p95", value: (row: StrategySummary) => formatLatency(row.p95_latency_ms), meta: (row: StrategySummary) => `${row.coverage.latency.available}/${row.coverage.latency.expected} · ${row.source.latency}` },
  { label: "Tỷ lệ thành công", value: (row: StrategySummary) => formatRate(row.success_rate), meta: (row: StrategySummary) => `${row.successful_cases}/${row.total_cases} cặp` },
  {
    label: "Ca chấm 0 điểm",
    value: (row: StrategySummary) => row.zero_score_cases == null ? "N/A" : String(row.zero_score_cases),
    meta: (row: StrategySummary) => `Trong ${row.coverage.quality.available} ca đã chấm`,
  },
  {
    label: "Lỗi thực thi",
    value: (row: StrategySummary) => row.execution_errors
      ? String(Object.values(row.execution_errors).reduce((sum, count) => sum + count, 0)) : "N/A",
    meta: (row: StrategySummary) => Object.entries(row.execution_errors ?? {})
      .map(([code, count]) => `${code} × ${count}`).join(" · "),
  },
];

export function ComparisonPanel({ projection }: { projection: ReportProjection }) {
  return <section className={dashboard.panel} aria-label="So sánh chiến lược">
    <div className={dashboard.panelHeading}><h2>So sánh chiến lược</h2><span>Nguồn {projection.results[0]?.source.execution ?? "N/A"}</span></div>
    <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label="Bảng chỉ số hai chiến lược">
      <table className={dashboard.table}>
        <thead><tr><th scope="col">Chỉ số</th>{projection.results.map((row) => <th key={row.strategy} scope="col">{strategyName[row.strategy]}</th>)}</tr></thead>
        <tbody>{metrics.map(({ label, value, meta }) => <tr key={label}>
          <th scope="row">{label}</th>{projection.results.map((row) => <td key={row.strategy}>{value(row)}<br /><small>{meta(row)}</small></td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

export function GroupsPanel({ projection, onCase }: { projection: ReportProjection; onCase: (ref: CaseReference) => void }) {
  return <section className={dashboard.panel} aria-label="Kết quả theo nhóm">
    <div className={dashboard.panelHeading}><h2>Kết quả theo nhóm</h2><span>{projection.groups.length} nhóm</span></div>
    {projection.groups.length > 0 ? <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label="Bảng kết quả theo nhóm">
      <table className={dashboard.table}>
        <thead><tr><th scope="col">Nhóm</th><th scope="col">Case</th><th scope="col">Quality</th><th scope="col">Chi phí lượt gọi</th><th scope="col">p95</th></tr></thead>
        <tbody>{projection.groups.map((group) => {
          const row = group.response_metrics;
          return <tr key={JSON.stringify([group.group_by, group.value, group.strategy])}>
            <th scope="row">
              {group.group_by === "actual_model" ? <ModelName id={group.value} fallback="Không có nhãn" /> : (group.value ?? "Không có nhãn")}
              <br /><small>{strategyName[group.strategy]}</small>
            </th>
            <td>{row.total_cases}</td><td>{formatQuality(row.quality_score)}<br /><small>{row.coverage.quality.available}/{row.coverage.quality.expected}</small></td>
            <td>{formatCost(group.attempt_cost_usd)}<br /><small>{group.attempt_cost_coverage.available}/{group.attempt_cost_coverage.expected}</small></td>
            <td>{formatLatency(row.p95_latency_ms)}<br /><small>{row.coverage.latency.available}/{row.coverage.latency.expected}</small></td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className={dashboard.empty}>Không có nhóm khớp bộ lọc.</p>}
    {projection.insights.length > 0 && <details className={styles.body}>
      <summary className={styles.flush}>Các nhóm cần xem lại</summary>
      <ul>{projection.insights.map((insight) => {
        const ref = insight.case_refs[0];
        const label = insight.kind === "highest_measured_cost" ? "Chi phí cao nhất" : insight.kind === "highest_measured_latency" ? "p95 cao nhất" : "Quality thấp nhất";
        return <li key={JSON.stringify([insight.strategy, insight.kind, insight.group_value])}>
          {label} · {projection.groups.some((group) => group.group_by === "actual_model" && group.value === insight.group_value)
            ? <ModelName id={insight.group_value} fallback="Không có nhãn" /> : (insight.group_value ?? "Không có nhãn")}
          {" · "}{strategyName[insight.strategy]} · {insight.coverage.available}/{insight.coverage.expected}
          {ref && <> · <button className={`${dashboard.textButton} ${styles.caseLink}`} type="button" onClick={() => onCase(ref)}>{ref.case_id}</button></>}
        </li>;
      })}</ul>
    </details>}
  </section>;
}
