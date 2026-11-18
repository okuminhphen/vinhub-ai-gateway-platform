import Link from "next/link";
import type { ReactNode } from "react";
import { previewRoleQuery, readSampleRole, sampleModels, sampleRoles, type SampleRole } from "./preview";
import styles from "./dashboard.module.css";

export function DashboardShell({
  current, role, children,
}: {
  current: "overview" | "requests" | "evaluations" | "shared-evaluation";
  role: SampleRole;
  children: ReactNode;
}) {
  const search = previewRoleQuery(role) ? `?role=${role}` : "";
  return (
    <div className={styles.shell}>
      <aside className={styles.sidebar}>
        <div className={styles.brand}>
          <span className={styles.brandMark} aria-hidden="true" />SmartRoute
        </div>
        <nav className={styles.nav} aria-label="Điều hướng">
          <Link href={`/overview${search}`} aria-current={current === "overview" ? "page" : undefined}>Overview</Link>
          <Link href={`/requests${search}`} aria-current={current === "requests" ? "page" : undefined}>Request Traces</Link>
          {process.env.NEXT_PUBLIC_F05_PREVIEW === "1" && role === "admin" && (
            <Link href="/evaluations" aria-current={current === "evaluations" ? "page" : undefined}>Evaluation</Link>
          )}
          {current === "shared-evaluation" && <span aria-current="page">Báo cáo của app</span>}
          <Link href="/">Trợ lý AI</Link>
        </nav>
      </aside>
      <main className={styles.main}>{children}</main>
    </div>
  );
}

export function PreviewRoleSelect({ role, onChange }: { role: SampleRole; onChange: (role: SampleRole) => void }) {
  return (
    <label className={styles.field}>
      Vai trò mẫu
      <select value={role} onChange={(event) => onChange(readSampleRole(event.target.value))}>
        {Object.entries(sampleRoles).map(([id, item]) => <option key={id} value={id}>{item.label}</option>)}
      </select>
    </label>
  );
}

type FilterValues = { application_id: string; model_id: string; from: string; to: string };

export function FilterFields({
  values, apps, onChange, children,
}: {
  values: FilterValues;
  apps: readonly string[];
  onChange: (field: keyof FilterValues, value: string) => void;
  children?: ReactNode;
}) {
  return (
    <>
      <label className={styles.field}>
        Ứng dụng
        <select value={values.application_id} onChange={(event) => onChange("application_id", event.target.value)}>
          {apps.length > 1 && <option value="">Mọi ứng dụng</option>}
          {apps.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>
      <label className={styles.field}>
        Model
        <select value={values.model_id} onChange={(event) => onChange("model_id", event.target.value)}>
          <option value="">Mọi model</option>
          {sampleModels.map((model) => <option key={model} value={model}>{model}</option>)}
        </select>
      </label>
      <label className={styles.field}>
        Từ ngày (UTC)
        <input type="date" value={values.from} onChange={(event) => onChange("from", event.target.value)} />
      </label>
      <label className={styles.field}>
        Đến trước ngày (UTC)
        <input type="date" value={values.to} onChange={(event) => onChange("to", event.target.value)} />
      </label>
      {children}
    </>
  );
}
