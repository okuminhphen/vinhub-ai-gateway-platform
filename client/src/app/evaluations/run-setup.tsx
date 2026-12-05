import type {
  DatasetMetadata,
  EvaluationKind,
  EvaluationRunInput,
  EvaluationRunView,
  RegressionCriteria,
  RubricVersion,
} from "@/lib/evaluations";
import type { PolicyVersion } from "@/lib/f03Api";
import { ModelName, PolicyName, useDisplayNames } from "@/components/DisplayNames";
import dashboard from "../_observability/dashboard.module.css";
import { runStatus } from "./evaluation-format";
import styles from "./evaluation.module.css";
import { tr } from "@/lib/i18n";
import { StatusBadge } from "@/components/ui";
const statusTone = { pending: "gray", running: "amber", completed: "green", failed: "red" } as const;


export type HistoryEntry = {
  runId: string;
  kind: EvaluationKind;
  status: EvaluationRunView["status"];
};

export type LiveOptionItem = { id: string; label: string };

export type LiveSetupState = {
  executionProfile: string;
  policies: PolicyVersion[];
  selectedPolicyKey: string;
  lockCandidate: boolean;
  baselineModels: LiveOptionItem[];
  baselineModelId: string;
  rubrics: RubricVersion[];
  rubricVersion: string;
  criteria: RegressionCriteria[];
  criteriaVersion: string;
  onPolicy: (key: string) => void;
  onBaseline: (id: string) => void;
  onRubric: (version: string) => void;
  onCriteria: (version: string) => void;
};

export const policyKey = (policy: Pick<PolicyVersion, "id" | "version">) => `${policy.id}::${policy.version}`;

export const fixtureVersions = {
  baseline_model_id: "model_strong",
  policy_id: "policy_001",
  policy_version: process.env.NEXT_PUBLIC_G1_DEMO_POLICY_VERSION ?? "policy_fixture_v1",
  rubric_version: "rubric_fixture_v1",
  execution_profile: "fixture_v1",
};

export function createFixtureInput(dataset: DatasetMetadata, kind: EvaluationKind): EvaluationRunInput {
  return {
    ...fixtureVersions,
    kind,
    dataset_id: dataset.dataset_id,
    dataset_version: dataset.version,
    criteria_version: kind === "regression" ? "criteria_fixture_v1" : null,
  };
}

export const kindName = { benchmark: "Benchmark", regression: "Regression" } as const;
export const datasetKey = (dataset: DatasetMetadata) => `${dataset.dataset_id}/${dataset.version}`;

export function RunHistory({ entries, selected, onSelect }: {
  entries: HistoryEntry[];
  selected: string | null;
  onSelect: (id: string) => void;
}) {
  return <section className={dashboard.panel} aria-labelledby="evaluation-history">
    <div className={dashboard.panelHeading}>
      <h2 id="evaluation-history">{tr("Lượt chạy trong phiên", "Runs in this session")}</h2>
      <span>{entries.length}{" "}{tr("lượt", "runs")}</span>
    </div>
    <div className={`${styles.body} ${styles.history}`}>
      {entries.length === 0 && <p className={styles.muted}>{tr("Chưa có lượt chạy trong phiên này.", "No runs in this session yet.")}</p>}
      {entries.map((entry) => <button key={entry.runId} type="button" aria-pressed={entry.runId === selected} onClick={() => onSelect(entry.runId)} title={entry.runId}>
        <strong>{kindName[entry.kind]}</strong>
        <StatusBadge tone={statusTone[entry.status]}>{runStatus[entry.status]}</StatusBadge>
        <code className={styles.muted}>{entry.runId.slice(0, 18)}…</code>
      </button>)}
    </div>
  </section>;
}

export function RunSetup({ datasets, kind, dataset, locked, lockKind, onKind, onDataset, onSubmit, live }: {
  datasets: DatasetMetadata[];
  kind: EvaluationKind;
  dataset: DatasetMetadata | undefined;
  locked: boolean;
  lockKind: boolean;
  onKind: (kind: EvaluationKind) => void;
  onDataset: (key: string) => void;
  onSubmit: () => void;
  live?: LiveSetupState;
}) {
  const names = useDisplayNames();
  const split = kind === "benchmark" ? "development" : "held_out";
  const available = datasets.filter((item) => item.kind === split && item.status === "published");
  const liveReady = !live || Boolean(
    live.selectedPolicyKey && live.baselineModelId && live.rubricVersion
    && (kind !== "regression" || live.criteriaVersion),
  );
  return <section className={dashboard.panel} aria-labelledby="evaluation-setup">
    <div className={dashboard.panelHeading}><h2 id="evaluation-setup">{tr("Cấu hình lượt chạy", "Run setup")}</h2></div>
    <form className={styles.body} onSubmit={(event) => { event.preventDefault(); onSubmit(); }}>
      <p className={styles.muted}>
        {live ? tr(`Nguồn: trực tiếp (live · ${live.executionProfile})`, `Source: live (live · ${live.executionProfile})`) : tr("Nguồn: dữ liệu mẫu (fixture)", "Source: sample data (fixture)")}
      </p>
      <fieldset disabled={locked}>
        <div className={styles.setup}>
        <label className={`${dashboard.field} ${styles.field}`}>
          {tr("Loại đánh giá", "Evaluation type")}{" "}
          <select value={kind} disabled={lockKind} onChange={(event) => onKind(event.target.value as EvaluationKind)}>
            <option value="benchmark">Benchmark</option><option value="regression">Regression held-out</option>
          </select>
        </label>
        <label className={`${dashboard.field} ${styles.field}`}>
          {tr("Phiên bản dataset", "Dataset version")}{" "}
          <select value={dataset ? datasetKey(dataset) : ""} onChange={(event) => onDataset(event.target.value)}>
            {available.length === 0 && <option value="">{tr("Chưa có dataset đã publish", "No published dataset")}</option>}
            {available.map((item) => <option key={datasetKey(item)} value={datasetKey(item)}>{datasetKey(item)}</option>)}
          </select>
        </label>
        {dataset && <p className={styles.muted}>{dataset.case_count} case · {split === "held_out" ? "Held-out" : "Development"}</p>}
        {live ? <>
          <label className={`${dashboard.field} ${styles.field}`}>
            {tr("Policy ứng viên", "Candidate policy")}{" "}
            <select value={live.selectedPolicyKey} disabled={live.lockCandidate} onChange={(event) => live.onPolicy(event.target.value)}>
              <option value="" disabled>{live.lockCandidate
                ? tr("Không tìm thấy phiên bản policy yêu cầu", "Requested policy version not found")
                : live.policies.length === 0 ? tr("Chưa có policy", "No policy")
                  : tr("Chọn policy ứng viên", "Choose a candidate policy")}</option>
              {live.policies.map((item) => (
                <option key={policyKey(item)} value={policyKey(item)}>{item.name} · {item.version}</option>
              ))}
            </select>
          </label>
          <label className={`${dashboard.field} ${styles.field}`}>
            Model baseline (Fixed Model)
            <select value={live.baselineModelId} onChange={(event) => live.onBaseline(event.target.value)}>
              {live.baselineModels.length === 0 && <option value="">{tr("Chưa có model khả dụng", "No available model")}</option>}
              {live.baselineModels.map((item) => {
                const name = names.model(item.id);
                return <option key={item.id} value={item.id}>{name === item.id ? item.label : name}</option>;
              })}
            </select>
          </label>
          <label className={`${dashboard.field} ${styles.field}`}>
            {tr("Rubric đã duyệt", "Approved rubric")}{" "}
            <select value={live.rubricVersion} onChange={(event) => live.onRubric(event.target.value)}>
              {live.rubrics.length === 0 && <option value="">{tr("Chưa có rubric rule đã duyệt", "No approved rubric rule")}</option>}
              {live.rubrics.map((item) => <option key={item.version} value={item.version}>{item.version} ({item.scorer_version})</option>)}
            </select>
          </label>
          {kind === "regression" && <label className={`${dashboard.field} ${styles.field}`}>
            {tr("Tiêu chí hồi quy đã duyệt", "Approved regression criteria")}{" "}
            <select value={live.criteriaVersion} onChange={(event) => live.onCriteria(event.target.value)}>
              {live.criteria.length === 0 && <option value="">{tr("Chưa có bộ tiêu chí đã duyệt", "No approved criteria set")}</option>}
              {live.criteria.map((item) => <option key={item.version} value={item.version}>{item.version} (≥{item.min_samples}{" "}{tr("mẫu)", "sample)")}</option>)}
            </select>
          </label>}
        </> : <dl className={styles.versions}>
          <div><dt>Baseline</dt><dd><ModelName id={fixtureVersions.baseline_model_id} /></dd></div>
          <div><dt>Candidate</dt><dd><PolicyName version={fixtureVersions.policy_version} /></dd></div>
          <div><dt>Rubric</dt><dd>{fixtureVersions.rubric_version}</dd></div>
          {kind === "regression" && <div><dt>{tr("Tiêu chí", "Criteria")}</dt><dd>criteria_fixture_v1</dd></div>}
        </dl>}
        <button className={`${styles.button} ${styles.primary}`} disabled={!dataset || !liveReady || locked} type="submit">{tr("Chạy đánh giá", "Run evaluation")}</button>
        </div>
      </fieldset>
    </form>
  </section>;
}
