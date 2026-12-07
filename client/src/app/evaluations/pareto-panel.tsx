import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { EvaluationHttpError, type ParetoComparison, type ParetoExclusion, type ParetoPoint,
  type ReportProjection } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { formatCost, formatLatency, utcTime } from "../_observability/format";
import { formatQuality, strategyName } from "./evaluation-format";
import styles from "./evaluation.module.css";
import type { ReportAccess } from "./report-access";
import { errorMessage } from "./use-run-history";
import { tr } from "@/lib/i18n";

const exclusionLabel: Record<ParetoExclusion, string> = {
  get INCOMPATIBLE_BENCHMARK() { return tr("Khác điều kiện benchmark", "Different benchmark conditions"); },
  get MISSING_METRIC() { return tr("Thiếu số đo", "Missing measurements"); },
  get INCOMPLETE_COVERAGE() { return tr("Độ phủ chưa đủ", "Insufficient coverage"); },
  get EXECUTION_ERROR() { return tr("Có lỗi thực thi", "Execution errors"); },
};

function resultHref(point: ParetoPoint, appId?: string) {
  return appId ? `/applications/${appId}/evaluation-reports/${point.report_id}`
    : `/evaluations?run_id=${point.run_id}`;
}

export function ParetoPanel({ access, report, onUnavailable }: {
  access: ReportAccess; report: ReportProjection; onUnavailable?: () => void;
}) {
  const [input, setInput] = useState("");
  const [formError, setFormError] = useState("");
  const [compare, setCompare] = useState<readonly string[]>([]);
  const [read, setRead] = useState<{ compare: readonly string[]; data?: ParetoComparison; error?: string }>();
  const visible = read?.compare === compare ? read : undefined;
  const appId = report.is_app_projection ? report.application_ids[0] : undefined;

  useEffect(() => {
    const abort = new AbortController();
    async function load() {
      try {
        const data = await access.pareto(compare, AbortSignal.any([abort.signal, AbortSignal.timeout(15_000)]));
        if (!abort.signal.aborted) setRead({ compare, data });
      } catch (error) {
        if (abort.signal.aborted) return;
        if (error instanceof EvaluationHttpError && error.status === 404 && onUnavailable) onUnavailable();
        else setRead({ compare, error: errorMessage(error) });
      }
    }
    void load();
    return () => abort.abort();
  }, [access, compare, onUnavailable]);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const ids = [...new Set(input.trim().split(/[,\s]+/).filter(Boolean))];
    if (ids.length > 8 || ids.some((id) => !/^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/.test(id))) {
      setFormError(tr("Nhập tối đa 8 mã báo cáo hợp lệ.", "Enter at most 8 valid report IDs."));
      return;
    }
    setFormError("");
    setCompare(ids);
  }

  const points = visible?.data?.points ?? [];
  const frontier = points.filter((point) => point.status === "frontier").length;

  return <section className={dashboard.panel} aria-label={tr("Biên Pareto", "Pareto frontier")}>
    <div className={dashboard.panelHeading}>
      <h2>{tr("Biên Pareto", "Pareto frontier")}</h2><span>{visible?.data ? tr(`${frontier}/${points.length} điểm trên biên`, `${frontier}/${points.length} points on frontier`) : tr("Chi phí · P95 · Quality", "Cost · P95 · Quality")}</span>
    </div>
    <form className={`${styles.body} ${dashboard.filters}`} onSubmit={submit}>
      <label className={dashboard.field}>{tr("Mã báo cáo đối chiếu", "Comparison report IDs")}{" "}
        <input value={input} onChange={(event) => setInput(event.target.value)} maxLength={1040}
          placeholder={tr("Tối đa 8 mã, cách nhau bằng dấu phẩy", "Up to 8 IDs, separated by commas")} />
      </label>
      <div className={styles.actions}><button type="submit">{tr("So sánh báo cáo", "Compare reports")}</button></div>
    </form>
    {formError && <p className={dashboard.empty} role="alert">{formError}</p>}
    {!visible && <p className={dashboard.empty} role="status">{tr("Đang đọc số đo đã lưu…", "Reading saved measurements…")}</p>}
    {visible?.error && <p className={dashboard.empty} role="alert">{visible.error}</p>}
    {visible?.data && <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng Pareto", "Pareto table")}>
      <table className={dashboard.table}>
        <thead><tr><th scope="col">{tr("Chiến lược và nguồn", "Strategy and source")}</th><th scope="col">{tr("Chi phí", "Cost")}</th><th scope="col">P95</th>
          <th scope="col">Quality</th><th scope="col">{tr("Kết luận", "Verdict")}</th></tr></thead>
        <tbody>{points.map((point) => {
          const { summary } = point;
          return <tr key={`${point.report_id}:${point.strategy}`}>
            <th scope="row">{strategyName[point.strategy]} · {point.configuration}<br />
              <Link className={dashboard.requestLink} href={resultHref(point, appId)}>{point.report_id}</Link><br />
              <small title={point.snapshot_hash}>{summary.total_cases} {tr("ca", "cases")} · {summary.source.execution} · {point.snapshot_hash.slice(0, 8)} · {utcTime.format(new Date(point.completed_at))} UTC</small>
            </th>
            <td>{formatCost(summary.total_cost_usd)}<br /><small>{summary.coverage.cost.available}/{summary.coverage.cost.expected} ca</small></td>
            <td>{formatLatency(summary.p95_latency_ms)}<br /><small>{summary.coverage.latency.available}/{summary.coverage.latency.expected} · {summary.source.latency}</small></td>
            <td>{formatQuality(summary.quality_score)}<br /><small>{summary.coverage.quality.available}/{summary.coverage.quality.expected} · {summary.source.quality}</small></td>
            <td>
              {point.status === "frontier" ? <span className={dashboard.status} data-status="success">{tr("Trên biên", "On frontier")}</span>
                : point.status === "dominated" && point.dominated_by ? <>{tr("Bị trội", "Dominated")}<br /><small>{strategyName[point.dominated_by.strategy]} · {point.dominated_by.report_id}</small></>
                  : <>{tr("Loại khỏi biên", "Excluded")}<br /><small>{point.exclusions.map((reason) => exclusionLabel[reason]).join(" · ")}</small></>}
            </td>
          </tr>;
        })}</tbody>
      </table>
    </div>}
  </section>;
}
