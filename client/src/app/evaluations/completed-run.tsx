import { useMemo } from "react";
import type { EvaluationRunView, ReportQuery } from "@/lib/evaluations";
import { runAccess } from "./report-access";
import { GatePanel, ReportVersions } from "./report-panels";
import { ReportResults } from "./report-results";
import { ReportShare } from "./report-share";

export function CompletedRun({ token, view, query, onQuery, loading }: {
  token: string;
  view: Extract<EvaluationRunView, { status: "completed" }>;
  query: ReportQuery;
  onQuery: (query: ReportQuery) => void;
  loading: boolean;
}) {
  const runId = view.run_id;
  const access = useMemo(() => runAccess(token, runId), [token, runId]);
  return <>
    <ReportVersions report={view.report} />
    {view.evidence && <GatePanel evidence={view.evidence} />}
    {view.report.kind === "benchmark" && <ReportShare token={token} reportId={view.report.report_id} applications={view.report.scope} />}
    <ReportResults access={access} report={view.analysis} query={query} onQuery={onQuery} loading={loading} />
  </>;
}
