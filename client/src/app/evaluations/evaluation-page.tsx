"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  EvaluationHttpError,
  EvaluationSubmission,
  getEvaluationDatasets,
  startEvaluation,
  type DatasetMetadata,
  type EvaluationKind,
  type EvaluationRunView,
  type ReportQuery,
} from "@/lib/evaluations";
import { useSessionUser } from "@/components/AppShell";
import { getToken } from "@/lib/f02Api";
import { g1DemoEnabled } from "@/lib/g1-demo";
import dashboard from "../_observability/dashboard.module.css";
import { CompletedRun } from "./completed-run";
import { runStatus } from "./evaluation-format";
import styles from "./evaluation.module.css";
import { createFixtureInput, datasetKey, fixtureVersions, RunHistory, RunSetup, type HistoryEntry } from "./run-setup";
import { errorMessage, useRun } from "./use-run-history";

const defaultQuery: ReportQuery = { group_by: "task_type" };

export function EvaluationPage() {
  const params = useSearchParams();
  const policyId = params.get("policy_id");
  const policyVersion = params.get("policy_version");
  const requestedKind = params.get("kind");
  const hasCandidate = policyId !== null || policyVersion !== null;
  const candidate = hasCandidate ? { id: policyId ?? "", version: policyVersion ?? "" } : undefined;
  const regression = requestedKind === "regression";
  const fixtureMatches = regression && candidate?.id === fixtureVersions.policy_id
    && candidate.version === fixtureVersions.policy_version;
  const candidateBlocked = hasCandidate && !fixtureMatches;
  const user = useSessionUser();
  const token = getToken();
  if (!user || !token) return null;
  if (user.role !== "platform_admin") {
    return <div className={dashboard.notice} role="alert">Chỉ Platform Admin được mở Evaluation.</div>;
  }

  return <div className={styles.stack}>
    <header className={dashboard.header}>
      <div><h1>Routing Evaluation</h1><p>So sánh Fixed Model và Intelligent Routing</p></div>
    </header>
    {candidate && <p className={dashboard.notice}>Ứng viên hồi quy <strong>{candidate.id || "—"}</strong> · <code>{candidate.version || "—"}</code></p>}
    {g1DemoEnabled && !candidateBlocked
      ? <EvaluationWorkspace key={JSON.stringify([user.id, regression, policyId, policyVersion])} token={token}
          initialKind={regression ? "regression" : "benchmark"} lockKind={hasCandidate} />
      : <p className={dashboard.notice} role="status">{g1DemoEnabled
          ? "Nguồn Evaluation mẫu chưa hỗ trợ đúng policy và phiên bản này."
          : "Nguồn hồi quy live chưa được cấu hình cho môi trường này."}</p>}
  </div>;
}

function EvaluationWorkspace({ token, initialKind, lockKind }: {
  token: string; initialKind: EvaluationKind; lockKind: boolean;
}) {
  const [datasetRead, setDatasetRead] = useState<{ items?: DatasetMetadata[]; error?: string }>();
  const [datasetRetry, setDatasetRetry] = useState(0);
  const [kind, setKind] = useState<EvaluationKind>(initialKind);
  const [chosenDataset, setChosenDataset] = useState("");
  const [entries, setEntries] = useState<HistoryEntry[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [query, setQuery] = useState(defaultQuery);
  const [refresh, setRefresh] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string>();
  const operation = useRef<{ submission: EvaluationSubmission; kind: EvaluationKind } | null>(null);
  const submissionInFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const items: DatasetMetadata[] = [];
        let cursor: string | undefined;
        do {
          const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
          const page = await getEvaluationDatasets(token, { limit: 50, cursor }, signal);
          items.push(...page.items);
          cursor = page.next_cursor ?? undefined;
        } while (cursor && !controller.signal.aborted);
        if (!controller.signal.aborted) setDatasetRead({ items });
      } catch (error) {
        if (!controller.signal.aborted) setDatasetRead({ error: errorMessage(error) });
      }
    }
    void load();
    return () => controller.abort();
  }, [datasetRetry, token]);

  const syncStatus = useCallback((view: EvaluationRunView) => {
    setEntries((current) => current.map((entry) => entry.runId === view.run_id && entry.status !== view.status
      ? { ...entry, status: view.status } : entry));
  }, []);

  const { read, previous } = useRun(token, selected, query, refresh, syncStatus);
  const view = read?.view ?? (!read ? previous : undefined);
  const datasets = datasetRead?.items ?? [];
  const available = datasets.filter((item) => item.status === "published" && item.kind === (kind === "benchmark" ? "development" : "held_out"));
  const dataset = available.find((item) => datasetKey(item) === chosenDataset) ?? available[0];

  function selectRun(id: string) {
    setSelected(id);
    setQuery(defaultQuery);
  }

  function clearRetry() {
    operation.current = null;
    setSubmitError(undefined);
  }

  async function submit() {
    if (!dataset || submissionInFlight.current) return;
    submissionInFlight.current = true;
    setSubmitting(true);
    setSubmitError(undefined);
    try {
      const next = operation.current ?? { kind, submission: new EvaluationSubmission(createFixtureInput(dataset, kind)) };
      operation.current = next;
      const accepted = await startEvaluation(token, next.submission, AbortSignal.timeout(15_000));
      operation.current = null;
      setEntries((current) => [{ runId: accepted.run_id, status: accepted.status, kind: next.kind }, ...current.filter((entry) => entry.runId !== accepted.run_id)]);
      selectRun(accepted.run_id);
    } catch (error) {
      if (error instanceof EvaluationHttpError && error.status < 500 && error.status !== 408 && error.status !== 429) operation.current = null;
      setSubmitError(errorMessage(error));
    } finally {
      submissionInFlight.current = false;
      setSubmitting(false);
    }
  }

  return <div className={styles.workspace}>
    <div className={styles.stack}>
      <RunHistory entries={entries} selected={selected} onSelect={selectRun} />
      <RunSetup datasets={datasets} dataset={dataset} kind={kind} locked={submitting} lockKind={lockKind}
        onKind={(next) => { clearRetry(); setKind(next); setChosenDataset(""); }}
        onDataset={(key) => { clearRetry(); setChosenDataset(key); }} onSubmit={() => void submit()} />
      {!datasetRead && <p role="status" className={dashboard.notice}>Đang tải dataset…</p>}
      {datasetRead?.error && <div className={dashboard.notice} role="alert">
        <p>{datasetRead.error}</p><button className={dashboard.textButton} type="button" onClick={() => { setDatasetRead(undefined); setDatasetRetry(datasetRetry + 1); }}>Tải lại dataset</button>
      </div>}
      {submitting && <p role="status" className={dashboard.notice}>Đang gửi lượt chạy…</p>}
      {submitError && <p role="alert" className={dashboard.notice}>{submitError}</p>}
    </div>
    <div className={styles.stack}>
      {!selected && <p className={dashboard.notice}>Chọn dataset và chạy đánh giá để xem kết quả tại đây.</p>}
      {selected && !read && !view && <p className={dashboard.notice} role="status">Đang tải lượt chạy…</p>}
      {read?.error && <div className={dashboard.notice} role="alert">
        <p>{read.error}</p><button className={dashboard.textButton} type="button" onClick={() => setRefresh(refresh + 1)}>Tải lại lượt chạy</button>
      </div>}
      {view && (view.status === "completed"
        ? <CompletedRun key={view.run_id} token={token} view={view} query={query} onQuery={setQuery} loading={!read} />
        : <RunProgress view={view} />)}
    </div>
  </div>;
}

function RunProgress({ view }: { view: Exclude<EvaluationRunView, { status: "completed" }> }) {
  const { completed_pairs, expected_pairs } = view.progress;
  return <section className={dashboard.panel} aria-label="Trạng thái lượt chạy">
    <div className={dashboard.panelHeading}><h2>{runStatus[view.status]}</h2></div>
    <div className={styles.body}>
      <p className={styles.muted}>{view.bindings.dataset_id}/{view.bindings.dataset_version}</p>
      <p role="status">{completed_pairs}/{expected_pairs} cặp hoàn tất</p>
      {view.status === "failed" ? <p role="alert">Lượt đánh giá dừng vì kết quả không hợp lệ. Bạn có thể chạy lại từ cấu hình. <code>{view.safe_error_code}</code></p>
        : <progress className={styles.progress} max={expected_pairs || 1} value={completed_pairs} aria-label="Tiến độ đánh giá" />}
    </div>
  </section>;
}
