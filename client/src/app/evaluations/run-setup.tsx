import type { DatasetMetadata, EvaluationKind, EvaluationRunInput, EvaluationRunView } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { runStatus } from "./evaluation-format";
import styles from "./evaluation.module.css";

export type HistoryEntry = {
  runId: string;
  kind: EvaluationKind;
  status: EvaluationRunView["status"];
};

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
      <h2 id="evaluation-history">Lượt chạy trong phiên</h2>
      <span>{entries.length} lượt</span>
    </div>
    <div className={`${styles.body} ${styles.history}`}>
      {entries.length === 0 && <p className={styles.muted}>Chưa có lượt chạy trong phiên này.</p>}
      {entries.map((entry) => <button key={entry.runId} type="button" aria-pressed={entry.runId === selected} onClick={() => onSelect(entry.runId)}>
        <strong>{kindName[entry.kind]}</strong>
        <span className={styles.muted}>{runStatus[entry.status]}</span>
        <code className={styles.muted}>{entry.runId}</code>
      </button>)}
    </div>
  </section>;
}

export function RunSetup({ datasets, kind, dataset, locked, lockKind, onKind, onDataset, onSubmit }: {
  datasets: DatasetMetadata[];
  kind: EvaluationKind;
  dataset: DatasetMetadata | undefined;
  locked: boolean;
  lockKind: boolean;
  onKind: (kind: EvaluationKind) => void;
  onDataset: (key: string) => void;
  onSubmit: () => void;
}) {
  const split = kind === "benchmark" ? "development" : "held_out";
  const available = datasets.filter((item) => item.kind === split && item.status === "published");
  return <section className={dashboard.panel} aria-labelledby="evaluation-setup">
    <div className={dashboard.panelHeading}><h2 id="evaluation-setup">Cấu hình lượt chạy</h2></div>
    <form className={styles.body} onSubmit={(event) => { event.preventDefault(); onSubmit(); }}>
      <p className={styles.muted}>Nguồn: dữ liệu mẫu (fixture)</p>
      <fieldset disabled={locked}>
        <label className={`${dashboard.field} ${styles.field}`}>
          Loại đánh giá
          <select value={kind} disabled={lockKind} onChange={(event) => onKind(event.target.value as EvaluationKind)}>
            <option value="benchmark">Benchmark</option><option value="regression">Regression held-out</option>
          </select>
        </label>
        <label className={`${dashboard.field} ${styles.field}`}>
          Phiên bản dataset
          <select value={dataset ? datasetKey(dataset) : ""} onChange={(event) => onDataset(event.target.value)}>
            {available.length === 0 && <option value="">Chưa có dataset đã publish</option>}
            {available.map((item) => <option key={datasetKey(item)} value={datasetKey(item)}>{datasetKey(item)}</option>)}
          </select>
        </label>
        {dataset && <p className={styles.muted}>{dataset.case_count} case · {split === "held_out" ? "Held-out" : "Development"}</p>}
        <dl className={styles.versions}>
          <div><dt>Baseline</dt><dd>{fixtureVersions.baseline_model_id}</dd></div>
          <div><dt>Candidate</dt><dd>{fixtureVersions.policy_id} · {fixtureVersions.policy_version}</dd></div>
          <div><dt>Rubric</dt><dd>{fixtureVersions.rubric_version}</dd></div>
          {kind === "regression" && <div><dt>Tiêu chí</dt><dd>criteria_fixture_v1</dd></div>}
        </dl>
        <button className={`${styles.button} ${styles.primary}`} disabled={!dataset || locked} type="submit">Chạy đánh giá</button>
      </fieldset>
    </form>
  </section>;
}
