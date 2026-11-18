import {
  exportAppEvaluationReport, exportEvaluationReport, getAppEvaluationCase, getAppEvaluationCases,
  getEvaluationCase, getEvaluationCases, type CaseReference, type EvaluationCaseView,
  type EvaluationExport, type Page, type ReportQuery,
} from "@/lib/evaluations";

export type ReportAccess = {
  cases: (query: ReportQuery, signal: AbortSignal) => Promise<Page<EvaluationCaseView>>;
  detail: (reference: CaseReference, signal: AbortSignal) => Promise<EvaluationCaseView>;
  export: (query: ReportQuery, signal: AbortSignal) => Promise<EvaluationExport>;
};

export function runAccess(token: string, runId: string): ReportAccess {
  return {
    cases: (query, signal) => getEvaluationCases(token, runId, query, signal),
    detail: (reference, signal) => getEvaluationCase(token, runId, reference, signal),
    export: (query, signal) => exportEvaluationReport(token, runId, query, signal),
  };
}

export function sharedAccess(token: string, appId: string, reportId: string): ReportAccess {
  return {
    cases: (query, signal) => getAppEvaluationCases(token, appId, reportId, query, signal),
    detail: (reference, signal) => getAppEvaluationCase(token, appId, reportId, reference, signal),
    export: (query, signal) => exportAppEvaluationReport(token, appId, reportId, query, signal),
  };
}
