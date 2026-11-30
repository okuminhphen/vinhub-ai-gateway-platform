import { useRef, useState } from "react";
import { EvaluationHttpError, type CaseReference, type ReportProjection, type ReportQuery } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { CaseDetail, CaseList } from "./case-panel";
import { outcomeName, strategyName } from "./evaluation-format";
import styles from "./evaluation.module.css";
import { ParetoPanel } from "./pareto-panel";
import { ComparisonPanel, GroupsPanel } from "./report-panels";
import type { ReportAccess } from "./report-access";
import { errorMessage } from "./use-run-history";

export function ReportResults({ access, report, query, onQuery, loading, onUnavailable }: {
  access: ReportAccess;
  report: ReportProjection;
  query: ReportQuery;
  onQuery: (query: ReportQuery) => void;
  loading: boolean;
  onUnavailable?: () => void;
}) {
  const [reference, setReference] = useState<CaseReference>();
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState<string>();
  const caseTrigger = useRef<HTMLElement | null>(null);

  function openCase(ref: CaseReference) {
    caseTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    setReference(ref);
  }

  function updateQuery(next: ReportQuery) {
    setReference(undefined);
    setExportError(undefined);
    onQuery(next);
  }

  async function downloadReport() {
    if (exporting) return;
    setExporting(true);
    setExportError(undefined);
    try {
      const payload = await access.export(query, AbortSignal.timeout(15_000));
      const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = report.is_app_projection ? `${report.report_id}-${report.application_ids[0]}.json` : `${report.run_id}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (error) {
      if (error instanceof EvaluationHttpError && error.status === 404 && onUnavailable) onUnavailable();
      else setExportError(errorMessage(error));
    } finally {
      setExporting(false);
    }
  }

  return <>
    <section className={dashboard.panel} aria-label="Bộ lọc báo cáo">
      <div className={dashboard.panelHeading}><h2>Bộ lọc báo cáo</h2><span>{report.report_id}</span></div>
      <div className={`${styles.body} ${dashboard.filters}`}>
        <label className={dashboard.field}>Nhóm theo
          <select value={query.group_by ?? "task_type"} onChange={(event) => updateQuery({ ...query, group_by: event.target.value as ReportQuery["group_by"] })}>
            <option value="task_type">Tác vụ</option><option value="difficulty">Độ khó</option><option value="actual_model">Model trả lời</option>
          </select>
        </label>
        <label className={dashboard.field}>Chiến lược
          <select value={query.strategy ?? ""} onChange={(event) => updateQuery({ ...query, strategy: (event.target.value || undefined) as ReportQuery["strategy"] })}>
            <option value="">Tất cả</option>{Object.entries(strategyName).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className={dashboard.field}>Kết quả case
          <select value={query.outcome ?? ""} onChange={(event) => updateQuery({ ...query, outcome: (event.target.value || undefined) as ReportQuery["outcome"] })}>
            <option value="">Tất cả</option>{Object.entries(outcomeName).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <div className={styles.actions}><button type="button" disabled={exporting || loading} onClick={() => void downloadReport()}>{exporting ? "Đang xuất…" : "Xuất JSON"}</button></div>
      </div>
      {exportError && <p className={styles.body} role="alert">{exportError}</p>}
    </section>
    {loading ? <p className={dashboard.notice} role="status">Đang tải kết quả theo bộ lọc…</p> : <ComparisonPanel projection={report} />}
    {report.kind === "benchmark" && <ParetoPanel
      key={report.report_id} access={access} report={report} onUnavailable={onUnavailable} />}
    {!loading && <>
      <GroupsPanel projection={report} onCase={openCase} />
      {reference && <CaseDetail key={reference.request_id} access={access} reference={reference} onUnavailable={onUnavailable} onClose={() => {
        setReference(undefined);
        caseTrigger.current?.focus();
      }} />}
      <CaseList key={JSON.stringify(query)} access={access} query={query} onCase={openCase} onUnavailable={onUnavailable} />
    </>}
  </>;
}
