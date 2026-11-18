import { useEffect, useState } from "react";
import { EvaluationHttpError, getEvaluationRun, type EvaluationRunView, type ReportQuery } from "@/lib/evaluations";

export function errorMessage(error: unknown) {
  return error instanceof EvaluationHttpError ? error.message : "Không kết nối được API Evaluation. Hãy thử lại.";
}

type RunRead = { key: string; view?: EvaluationRunView; error?: string };

export function useRun(token: string, runId: string | null, query: ReportQuery, refresh: number, onStatus: (view: EvaluationRunView) => void) {
  const key = JSON.stringify([runId, query, refresh]);
  const [read, setRead] = useState<RunRead>();

  useEffect(() => {
    if (!runId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function load(id: string) {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const view = await getEvaluationRun(token, id, query, signal);
        if (controller.signal.aborted) return;
        setRead({ key, view });
        onStatus(view);
        if (view.status === "pending" || view.status === "running") timer = setTimeout(() => void load(id), 750);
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
