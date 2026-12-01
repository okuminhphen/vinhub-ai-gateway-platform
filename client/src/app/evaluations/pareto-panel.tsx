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

const exclusionLabel: Record<ParetoExclusion, string> = {
  INCOMPATIBLE_BENCHMARK: "Khác điều kiện benchmark",
  MISSING_METRIC: "Thiếu số đo",
  INCOMPLETE_COVERAGE: "Độ phủ chưa đủ",
  EXECUTION_ERROR: "Có lỗi thực thi",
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
      setFormError("Nhập tối đa 8 mã báo cáo hợp lệ.");
      return;
    }
    setFormError("");
    setCompare(ids);
  }

  const points = visible?.data?.points ?? [];
  const frontier = points.filter((point) => point.status === "frontier").length;

  return <section className={dashboard.panel} aria-label="Biên Pareto">
    <div className={dashboard.panelHeading}>
      <h2>Biên Pareto</h2><span>{visible?.data ? `${frontier}/${points.length} điểm trên biên` : "Chi phí · P95 · Quality"}</span>
    </div>
    <form className={`${styles.body} ${dashboard.filters}`} onSubmit={submit}>
      <label className={dashboard.field}>Mã báo cáo đối chiếu
        <input value={input} onChange={(event) => setInput(event.target.value)} maxLength={1040}
          placeholder="Tối đa 8 mã, cách nhau bằng dấu phẩy" />
      </label>
      <div className={styles.actions}><button type="submit">So sánh báo cáo</button></div>
    </form>
    {formError && <p className={dashboard.empty} role="alert">{formError}</p>}
    {!visible && <p className={dashboard.empty} role="status">Đang đọc số đo đã lưu…</p>}
    {visible?.error && <p className={dashboard.empty} role="alert">{visible.error}</p>}
    {visible?.data && <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label="Bảng Pareto">
      <table className={dashboard.table}>
        <thead><tr><th scope="col">Chiến lược và nguồn</th><th scope="col">Chi phí</th><th scope="col">P95</th>
          <th scope="col">Quality</th><th scope="col">Kết luận</th></tr></thead>
        <tbody>{points.map((point) => {
          const { summary } = point;
          return <tr key={`${point.report_id}:${point.strategy}`}>
            <th scope="row">{strategyName[point.strategy]} · {point.configuration}<br />
              <Link className={dashboard.requestLink} href={resultHref(point, appId)}>{point.report_id}</Link><br />
              <small title={point.snapshot_hash}>{summary.total_cases} ca · {summary.source.execution} · {point.snapshot_hash.slice(0, 8)} · {utcTime.format(new Date(point.completed_at))} UTC</small>
            </th>
            <td>{formatCost(summary.total_cost_usd)}<br /><small>{summary.coverage.cost.available}/{summary.coverage.cost.expected} ca</small></td>
            <td>{formatLatency(summary.p95_latency_ms)}<br /><small>{summary.coverage.latency.available}/{summary.coverage.latency.expected} · {summary.source.latency}</small></td>
            <td>{formatQuality(summary.quality_score)}<br /><small>{summary.coverage.quality.available}/{summary.coverage.quality.expected} · {summary.source.quality}</small></td>
            <td>
              {point.status === "frontier" ? <span className={dashboard.status} data-status="success">Trên biên</span>
                : point.status === "dominated" && point.dominated_by ? <>Bị trội<br /><small>{strategyName[point.dominated_by.strategy]} · {point.dominated_by.report_id}</small></>
                  : <>Loại khỏi biên<br /><small>{point.exclusions.map((reason) => exclusionLabel[reason]).join(" · ")}</small></>}
            </td>
          </tr>;
        })}</tbody>
      </table>
    </div>}
  </section>;
}
