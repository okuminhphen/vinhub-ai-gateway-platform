import {
  exportAppEvaluationReport, exportEvaluationReport, getAppEvaluationCase, getAppEvaluationCases, getAppEvaluationPareto,
  getEvaluationPareto,
  getEvaluationCase, getEvaluationCases, type CaseReference, type EvaluationCaseView,
  type EvaluationExport, type Page, type ParetoComparison, type ReportQuery,
} from "@/lib/evaluations";

export type ReportAccess = {
  pareto: (reports: readonly string[], signal: AbortSignal) => Promise<ParetoComparison>;
  cases: (query: ReportQuery, signal: AbortSignal) => Promise<Page<EvaluationCaseView>>;
  detail: (reference: CaseReference, signal: AbortSignal) => Promise<EvaluationCaseView>;
  export: (query: ReportQuery, signal: AbortSignal) => Promise<EvaluationExport>;
};

export function runAccess(token: string, runId: string): ReportAccess {
  return {
    pareto: (reports, signal) => getEvaluationPareto(token, runId, reports, signal),
    cases: (query, signal) => getEvaluationCases(token, runId, query, signal),
    detail: (reference, signal) => getEvaluationCase(token, runId, reference, signal),
    export: (query, signal) => exportEvaluationReport(token, runId, query, signal),
  };
}

export function sharedAccess(token: string, appId: string, reportId: string): ReportAccess {
  return {
    pareto: (reports, signal) => getAppEvaluationPareto(token, appId, reportId, reports, signal),
    cases: (query, signal) => getAppEvaluationCases(token, appId, reportId, query, signal),
    detail: (reference, signal) => getAppEvaluationCase(token, appId, reportId, reference, signal),
    export: (query, signal) => exportAppEvaluationReport(token, appId, reportId, query, signal),
  };
}
