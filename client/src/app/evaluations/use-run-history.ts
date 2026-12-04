import { useEffect, useState } from "react";
import {
  EvaluationHttpError,
  getEvaluationRun,
  isStalled,
  markProgress,
  type EvaluationRunView,
  type ProgressMark,
  type ReportQuery,
} from "@/lib/evaluations";
import { tr } from "@/lib/i18n";

export function errorMessage(error: unknown) {
  return error instanceof EvaluationHttpError ? error.message : tr("Không kết nối được API Evaluation. Hãy thử lại.", "Could not reach the Evaluation API. Please try again.");
}

type RunRead = { key: string; view?: EvaluationRunView; error?: string; stalled?: boolean };

export function useRun(token: string, runId: string | null, query: ReportQuery, refresh: number, onStatus: (view: EvaluationRunView) => void) {
  const key = JSON.stringify([runId, query, refresh]);
  const [read, setRead] = useState<RunRead>();

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    let mark: ProgressMark | undefined;

    async function load(id: string) {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const view = await getEvaluationRun(token, id, query, signal);
        if (controller.signal.aborted) return;
        const active = view.status === "pending" || view.status === "running";
        if (active) mark = markProgress(mark, view, Date.now());
        const stalled = active && mark !== undefined && isStalled(mark, Date.now());
        setRead({ key, view, stalled });
        onStatus(view);
        if (active && !stalled) timer = setTimeout(() => void load(id), 750);
      } catch (error) {
        if (!controller.signal.aborted) setRead({ key, error: errorMessage(error) });
      }
    }

    void load(runId);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [key, onStatus, query, runId, token]);

  return {
    read: read?.key === key ? read : undefined,
    previous: read?.view?.run_id === runId ? read.view : undefined,
  };
}
