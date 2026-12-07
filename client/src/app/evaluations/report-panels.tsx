import type { CaseReference, ReportProjection, StrategySummary } from "@/lib/evaluations";
import { ModelName } from "@/components/DisplayNames";
import dashboard from "../_observability/dashboard.module.css";
import { formatCost, formatLatency, formatRate } from "../_observability/format";
import { formatQuality, strategyName } from "./evaluation-format";
import styles from "./evaluation.module.css";
import { tr } from "@/lib/i18n";

const metrics = [
  { get label() { return tr("Chất lượng", "Quality"); }, value: (row: StrategySummary) => formatQuality(row.quality_score), meta: (row: StrategySummary) => `${row.coverage.quality.available}/${row.coverage.quality.expected} · ${row.source.quality}` },
  { get label() { return tr("Chi phí", "Cost"); }, value: (row: StrategySummary) => formatCost(row.total_cost_usd), meta: (row: StrategySummary) => tr(`${row.coverage.cost.available}/${row.coverage.cost.expected} cặp · ${row.coverage.cost_calls.available}/${row.coverage.cost_calls.expected} lượt gọi`, `${row.coverage.cost.available}/${row.coverage.cost.expected} pairs · ${row.coverage.cost_calls.available}/${row.coverage.cost_calls.expected} calls`) },
  { get label() { return tr("Độ trễ p95", "Latency p95"); }, value: (row: StrategySummary) => formatLatency(row.p95_latency_ms), meta: (row: StrategySummary) => `${row.coverage.latency.available}/${row.coverage.latency.expected} · ${row.source.latency}` },
  { get label() { return tr("Tỷ lệ thành công", "Success rate"); }, value: (row: StrategySummary) => formatRate(row.success_rate), meta: (row: StrategySummary) => tr(`${row.successful_cases}/${row.total_cases} cặp`, `${row.successful_cases}/${row.total_cases} pairs`) },
  {
    get label() { return tr("Ca chấm 0 điểm", "Cases scored 0"); },
    value: (row: StrategySummary) => row.zero_score_cases == null ? "N/A" : String(row.zero_score_cases),
    meta: (row: StrategySummary) => tr(`Trong ${row.coverage.quality.available} ca đã chấm`, `Of ${row.coverage.quality.available} scored cases`),
  },
  {
    get label() { return tr("Lỗi thực thi", "Execution errors"); },
    value: (row: StrategySummary) => row.execution_errors
      ? String(Object.values(row.execution_errors).reduce((sum, count) => sum + count, 0)) : "N/A",
    meta: (row: StrategySummary) => Object.entries(row.execution_errors ?? {})
      .map(([code, count]) => `${code} × ${count}`).join(" · "),
  },
];

export function ComparisonPanel({ projection }: { projection: ReportProjection }) {
  return <section className={dashboard.panel} aria-label={tr("So sánh chiến lược", "Strategy comparison")}>
    <div className={dashboard.panelHeading}><h2>{tr("So sánh chiến lược", "Strategy comparison")}</h2><span>{tr("Nguồn", "Source")}{" "}{projection.results[0]?.source.execution ?? "N/A"}</span></div>
    <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng chỉ số hai chiến lược", "Metrics of the two strategies")}>
      <table className={dashboard.table}>
        <thead><tr><th scope="col">{tr("Chỉ số", "Metric")}</th>{projection.results.map((row) => <th key={row.strategy} scope="col">{strategyName[row.strategy]}</th>)}</tr></thead>
        <tbody>{metrics.map(({ label, value, meta }) => <tr key={label}>
          <th scope="row">{label}</th>{projection.results.map((row) => <td key={row.strategy}>{value(row)}<br /><small>{meta(row)}</small></td>)}
        </tr>)}</tbody>
      </table>
    </div>
  </section>;
}

export function GroupsPanel({ projection, onCase }: { projection: ReportProjection; onCase: (ref: CaseReference) => void }) {
  return <section className={dashboard.panel} aria-label={tr("Kết quả theo nhóm", "Results by group")}>
    <div className={dashboard.panelHeading}><h2>{tr("Kết quả theo nhóm", "Results by group")}</h2><span>{projection.groups.length}{" "}{tr("nhóm", "groups")}</span></div>
    {projection.groups.length > 0 ? <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng kết quả theo nhóm", "Results by group table")}>
      <table className={dashboard.table}>
        <thead><tr><th scope="col">{tr("Nhóm", "Group")}</th><th scope="col">Case</th><th scope="col">Quality</th><th scope="col">{tr("Chi phí lượt gọi", "Call cost")}</th><th scope="col">p95</th></tr></thead>
        <tbody>{projection.groups.map((group) => {
          const row = group.response_metrics;
          return <tr key={JSON.stringify([group.group_by, group.value, group.strategy])}>
            <th scope="row">
              {group.group_by === "actual_model" ? <ModelName id={group.value} fallback={tr("Không có nhãn", "No label")} /> : (group.value ?? tr("Không có nhãn", "No label"))}
              <br /><small>{strategyName[group.strategy]}</small>
            </th>
            <td>{row.total_cases}</td><td>{formatQuality(row.quality_score)}<br /><small>{row.coverage.quality.available}/{row.coverage.quality.expected}</small></td>
            <td>{formatCost(group.attempt_cost_usd)}<br /><small>{group.attempt_cost_coverage.available}/{group.attempt_cost_coverage.expected}</small></td>
            <td>{formatLatency(row.p95_latency_ms)}<br /><small>{row.coverage.latency.available}/{row.coverage.latency.expected}</small></td>
          </tr>;
        })}</tbody>
      </table>
    </div> : <p className={dashboard.empty}>{tr("Không có nhóm khớp bộ lọc.", "No groups match the filters.")}</p>}
    {projection.insights.length > 0 && <details className={styles.body}>
      <summary className={styles.flush}>{tr("Các nhóm cần xem lại", "Groups to review")}</summary>
      <ul>{projection.insights.map((insight) => {
        const ref = insight.case_refs[0];
        const label = insight.kind === "highest_measured_cost" ? tr("Chi phí cao nhất", "Highest cost") : insight.kind === "highest_measured_latency" ? tr("p95 cao nhất", "Highest p95") : tr("Quality thấp nhất", "Lowest quality");
        return <li key={JSON.stringify([insight.strategy, insight.kind, insight.group_value])}>
          {label} · {projection.groups.some((group) => group.group_by === "actual_model" && group.value === insight.group_value)
            ? <ModelName id={insight.group_value} fallback={tr("Không có nhãn", "No label")} /> : (insight.group_value ?? tr("Không có nhãn", "No label"))}
          {" · "}{strategyName[insight.strategy]} · {insight.coverage.available}/{insight.coverage.expected}
          {ref && <> · <button className={`${dashboard.textButton} ${styles.caseLink}`} type="button" onClick={() => onCase(ref)}>{ref.case_id}</button></>}
        </li>;
      })}</ul>
    </details>}
  </section>;
}
