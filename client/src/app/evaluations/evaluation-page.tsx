"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  EvaluationHttpError,
  EvaluationSubmission,
  getEvaluationDatasets,
  getEvaluationOptions,
  resumeEvaluationRun,
  startEvaluation,
  type DatasetMetadata,
  type EvaluationKind,
  type EvaluationOptions,
  type EvaluationRunInput,
  type EvaluationRunView,
  type ReportQuery,
} from "@/lib/evaluations";
import { useSessionUser } from "@/components/AppShell";
import { getToken } from "@/lib/f02Api";
import { f03Api, type CatalogModel, type PolicyVersion } from "@/lib/f03Api";
import { g1DemoEnabled } from "@/lib/g1-demo";
import dashboard from "../_observability/dashboard.module.css";
import { CompletedRun } from "./completed-run";
import styles from "./evaluation.module.css";
import {
  createFixtureInput,
  datasetKey,
  fixtureVersions,
  policyKey,
  RunHistory,
  RunSetup,
  type HistoryEntry,
  type LiveSetupState,
} from "./run-setup";
import { RunProgress } from "./run-progress";
import { errorMessage, useRun } from "./use-run-history";
import { tr } from "@/lib/i18n";
import { EmptyState, SegmentTabs, btnPrimary } from "@/components/ui";

const defaultQuery: ReportQuery = { group_by: "task_type" };

function policyModels(policy: PolicyVersion | undefined, catalog: CatalogModel[]) {
  if (!policy) return [];
  const names = new Map(catalog.map((item) => [item.id, item.model_name]));
  const ids = new Set<string>();
  for (const rule of policy.rules) {
    if (rule.primary_model) ids.add(rule.primary_model);
    for (const fb of rule.fallback_models) ids.add(fb);
  }
  for (const fb of policy.global_fallback_models) ids.add(fb);
  return [...ids].map((id) => ({ id, label: names.get(id) ?? id }));
}

export function EvaluationPage() {
  const params = useSearchParams();
  const policyId = params.get("policy_id");
  const policyVersion = params.get("policy_version");
  const requestedKind = params.get("kind");
  const reportRun = params.get("run_id");
  const hasCandidate = policyId !== null || policyVersion !== null;
  const candidate = hasCandidate ? { id: policyId ?? "", version: policyVersion ?? "" } : undefined;
  const regression = requestedKind === "regression";
  const user = useSessionUser();
  const token = getToken();
  const [liveCheck, setLiveCheck] = useState<{
    done: boolean;
    options?: EvaluationOptions;
    policies?: PolicyVersion[];
    models?: CatalogModel[];
  }>({ done: false });

  useEffect(() => {
    if (!token || user?.role !== "platform_admin") return;
    const controller = new AbortController();
    async function probe() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const options = await getEvaluationOptions(token!, signal);
        if (options.execution_mode === "live") {
          const [policyList, modelList] = await Promise.all([f03Api.policies(), f03Api.models()]);
          let policies = policyList.items;
          if (candidate?.id && candidate.version && !policies.some((p) => p.id === candidate.id && p.version === candidate.version)) {
            try {
              const allVersions = (await f03Api.versions(candidate.id)).items;
              const match = allVersions.find((v) => v.version === candidate.version);
              if (match) policies = [match, ...policies];
            } catch { /* Handled if policy does not exist. */ }
          }
          if (!controller.signal.aborted) {
            setLiveCheck({ done: true, options, policies, models: modelList.items });
          }
          return;
        }
        if (!controller.signal.aborted) setLiveCheck({ done: true, options });
      } catch {
        if (!controller.signal.aborted) setLiveCheck({ done: true });
      }
    }
    void probe();
    return () => controller.abort();
  }, [token, user?.role, candidate?.id, candidate?.version]);

  if (!user || !token) return null;
  if (user.role !== "platform_admin") {
    return <div className={dashboard.notice} role="alert">{tr("Chỉ Platform Admin được mở Evaluation.", "Only Platform Admins can open Evaluation.")}</div>;
  }

  const isLive = liveCheck.options?.execution_mode === "live";
  const fixtureMatches = regression && candidate?.id === fixtureVersions.policy_id
    && candidate.version === fixtureVersions.policy_version;
  const candidateBlocked = !isLive && hasCandidate && !fixtureMatches;
  const canOpen = isLive || (g1DemoEnabled && !candidateBlocked);

  return <div className={styles.stack}>
    <header className={dashboard.header}>
      <div><h1>Routing Evaluation</h1><p>{tr("So sánh Fixed Model và Intelligent Routing", "Compare Fixed Model and Intelligent Routing")}</p></div>
    </header>
    {candidate && <p className={dashboard.notice}>{tr("Ứng viên hồi quy", "Regression candidate")}{" "}<strong>{candidate.id || "—"}</strong> · <code>{candidate.version || "—"}</code></p>}
    {!liveCheck.done
      ? <p className={dashboard.notice} role="status">{tr("Đang kiểm tra nguồn Evaluation…", "Checking the Evaluation source…")}</p>
      : canOpen
        ? <EvaluationWorkspace
            key={JSON.stringify([user.id, isLive, regression, policyId, policyVersion, reportRun])}
            token={token}
            initialKind={regression ? "regression" : "benchmark"}
            lockKind={hasCandidate}
            liveOptions={isLive ? liveCheck.options : undefined}
            livePolicies={isLive ? liveCheck.policies : undefined}
            liveModels={isLive ? liveCheck.models : undefined}
            requestedCandidate={candidate}
            reportRun={reportRun}
          />
        : <p className={dashboard.notice} role="status">{g1DemoEnabled
            ? tr("Nguồn Evaluation mẫu chưa hỗ trợ đúng policy và phiên bản này.", "The sample Evaluation source does not support this policy version.")
            : tr("Nguồn hồi quy live chưa được cấu hình cho môi trường này.", "Live regression is not configured in this environment.")}</p>}
  </div>;
}

function EvaluationWorkspace({
  token,
  initialKind,
  lockKind,
  liveOptions,
  livePolicies,
  liveModels,
  requestedCandidate,
  reportRun,
}: {
  token: string;
  initialKind: EvaluationKind;
  lockKind: boolean;
  liveOptions?: EvaluationOptions;
  livePolicies?: PolicyVersion[];
  liveModels?: CatalogModel[];
  requestedCandidate?: { id: string; version: string };
  reportRun: string | null;
}) {
  const [datasetRead, setDatasetRead] = useState<{ items?: DatasetMetadata[]; error?: string }>();
  const [datasetRetry, setDatasetRetry] = useState(0);
  const [kind, setKind] = useState<EvaluationKind>(initialKind);
  const [chosenDataset, setChosenDataset] = useState("");
  const [entries, setEntries] = useState<HistoryEntry[]>(() =>
    (liveOptions?.runs ?? []).map((item) => ({ runId: item.run_id, kind: item.kind, status: item.status })),
  );
  const [selected, setSelected] = useState<string | null>(reportRun);
  // Tab mặc định: kết quả khi đã có lịch sử hoặc đang xem báo cáo; cấu hình khi đi từ Policies hoặc chưa có lượt nào.
  const [tab, setTab] = useState<"results" | "new">(() =>
    reportRun || (!lockKind && (liveOptions?.runs?.length ?? 0) > 0) ? "results" : "new");
  const [query, setQuery] = useState(defaultQuery);
  const [refresh, setRefresh] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string>();
  const [resume, setResume] = useState<{ runId: string; pending: boolean; error?: string }>();
  const operation = useRef<{ submission: EvaluationSubmission; kind: EvaluationKind } | null>(null);
  const submissionInFlight = useRef(false);

  const policies = useMemo(() => livePolicies ?? [], [livePolicies]);
  const [selectedPolicyKey, setSelectedPolicyKey] = useState(() => {
    if (!liveOptions) return "";
    if (requestedCandidate?.id && requestedCandidate.version) {
      const exact = (livePolicies ?? []).find(
        (p) => p.id === requestedCandidate.id && p.version === requestedCandidate.version,
      );
      if (exact) return policyKey(exact);
    }
    return livePolicies?.[0] ? policyKey(livePolicies[0]) : "";
  });
  const selectedPolicy = policies.find((item) => policyKey(item) === selectedPolicyKey) ?? policies[0];
  const baselineModels = useMemo(() => policyModels(selectedPolicy, liveModels ?? []), [selectedPolicy, liveModels]);
  const [chosenBaseline, setChosenBaseline] = useState("");
  const baselineModelId = baselineModels.some((item) => item.id === chosenBaseline)
    ? chosenBaseline
    : (baselineModels[0]?.id ?? "");

  const rubrics = liveOptions?.rubrics ?? [];
  const [chosenRubric, setChosenRubric] = useState("");
  const rubricVersion = rubrics.some((item) => item.version === chosenRubric)
    ? chosenRubric
    : (rubrics[0]?.version ?? "");

  const criteriaList = liveOptions?.criteria ?? [];
  const [chosenCriteria, setChosenCriteria] = useState("");
  const criteriaVersion = criteriaList.some((item) => item.version === chosenCriteria)
    ? chosenCriteria
    : (criteriaList[0]?.version ?? "");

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

  function buildInput(targetDataset: DatasetMetadata): EvaluationRunInput {
    if (!liveOptions || !selectedPolicy) return createFixtureInput(targetDataset, kind);
    return {
      kind,
      dataset_id: targetDataset.dataset_id,
      dataset_version: targetDataset.version,
      baseline_model_id: baselineModelId,
      policy_id: selectedPolicy.id,
      policy_version: selectedPolicy.version,
      rubric_version: rubricVersion,
      criteria_version: kind === "regression" ? criteriaVersion : null,
      execution_profile: liveOptions.execution_profile,
    };
  }

  async function submit() {
    if (!dataset || submissionInFlight.current) return;
    submissionInFlight.current = true;
    setSubmitting(true);
    setSubmitError(undefined);
    try {
      const next = operation.current ?? { kind, submission: new EvaluationSubmission(buildInput(dataset)) };
      operation.current = next;
      const accepted = await startEvaluation(token, next.submission, AbortSignal.timeout(15_000));
      operation.current = null;
      setEntries((current) => [{ runId: accepted.run_id, status: accepted.status, kind: next.kind }, ...current.filter((entry) => entry.runId !== accepted.run_id)]);
      selectRun(accepted.run_id);
      setTab("results");
    } catch (error) {
      if (error instanceof EvaluationHttpError && error.status < 500 && error.status !== 408 && error.status !== 429) operation.current = null;
      setSubmitError(errorMessage(error));
    } finally {
      submissionInFlight.current = false;
      setSubmitting(false);
    }
  }

  async function resumeRun(runId: string) {
    setResume({ runId, pending: true });
    try {
      await resumeEvaluationRun(token, runId, AbortSignal.timeout(15_000));
      setResume(undefined);
    } catch (error) {
      setResume({ runId, pending: false, error: error instanceof EvaluationHttpError && error.status === 409
        ? tr("Chưa thể chạy tiếp: lượt này vẫn đang được xử lý, đã hoàn tất, hoặc cấu hình runtime đã đổi.", "Cannot resume: this run is still processing, already finished, or the runtime configuration changed.")
        : errorMessage(error) });
    }
    // Đọc lại trạng thái và bắt đầu tự hỏi lại từ đầu.
    setRefresh((value) => value + 1);
  }

  const liveSetup: LiveSetupState | undefined = liveOptions ? {
    executionProfile: liveOptions.execution_profile,
    policies,
    selectedPolicyKey: selectedPolicy ? policyKey(selectedPolicy) : "",
    lockCandidate: Boolean(requestedCandidate?.id && requestedCandidate.version),
    baselineModels,
    baselineModelId,
    rubrics,
    rubricVersion,
    criteria: criteriaList,
    criteriaVersion,
    onPolicy: (next) => { clearRetry(); setSelectedPolicyKey(next); setChosenBaseline(""); },
    onBaseline: (next) => { clearRetry(); setChosenBaseline(next); },
    onRubric: (next) => { clearRetry(); setChosenRubric(next); },
    onCriteria: (next) => { clearRetry(); setChosenCriteria(next); },
  } : undefined;

  return <div className={styles.workspace}>
    <div className="flex flex-wrap items-end justify-between gap-3">
      <SegmentTabs className="flex-1" label="Evaluation" value={tab} onChange={setTab} options={[
        { id: "results", label: tr(`Lượt chạy & Kết quả · ${entries.length}`, `Runs & Results · ${entries.length}`) },
        { id: "new", label: tr("Chạy đánh giá mới", "New evaluation") },
      ]} />
      {tab === "results" && <button type="button" className={btnPrimary} onClick={() => setTab("new")}>{tr("+ Chạy đánh giá mới", "+ New evaluation")}</button>}
    </div>
    {tab === "new" && <div className={`${styles.stack} ${styles.narrow}`}>
      <RunSetup datasets={datasets} dataset={dataset} kind={kind} locked={submitting} lockKind={lockKind} live={liveSetup}
        onKind={(next) => { clearRetry(); setKind(next); setChosenDataset(""); }}
        onDataset={(key) => { clearRetry(); setChosenDataset(key); }} onSubmit={() => void submit()} />
      {!datasetRead && <p role="status" className={dashboard.notice}>{tr("Đang tải dataset…", "Loading datasets…")}</p>}
      {datasetRead?.error && <div className={dashboard.notice} role="alert">
        <p>{datasetRead.error}</p><button className={dashboard.textButton} type="button" onClick={() => { setDatasetRead(undefined); setDatasetRetry(datasetRetry + 1); }}>{tr("Tải lại dataset", "Reload datasets")}</button>
      </div>}
      {submitting && <p role="status" className={dashboard.notice}>{tr("Đang gửi lượt chạy…", "Submitting run…")}</p>}
      {submitError && <p role="alert" className={dashboard.notice}>{submitError}</p>}
    </div>}
    {tab === "results" && <div className={styles.split}>
    <RunHistory entries={entries} selected={selected} onSelect={selectRun} />
    <div className={styles.stack}>
      {!selected && <section className={dashboard.panel}><EmptyState>{entries.length ? tr("Chọn một lượt trong danh sách để xem kết quả.", "Pick a run from the list to see its results.") : tr("Chưa có lượt chạy nào. Mở tab Chạy đánh giá mới để bắt đầu.", "No runs yet. Open New evaluation to start.")}</EmptyState></section>}
      {selected && !read && !view && <p className={dashboard.notice} role="status">{tr("Đang tải lượt chạy…", "Loading run…")}</p>}
      {read?.error && <div className={dashboard.notice} role="alert">
        <p>{read.error}</p><button className={dashboard.textButton} type="button" onClick={() => setRefresh(refresh + 1)}>{tr("Tải lại lượt chạy", "Reload run")}</button>
      </div>}
      {view && (view.status === "completed"
        ? <CompletedRun key={view.run_id} token={token} view={view} query={query} onQuery={setQuery} loading={!read} />
        : <RunProgress view={view} stalled={read?.stalled === true}
            resuming={resume?.runId === view.run_id && resume.pending}
            resumeError={resume?.runId === view.run_id ? resume.error : undefined}
            onResume={() => void resumeRun(view.run_id)} />)}
    </div>
    </div>}
  </div>;
}
