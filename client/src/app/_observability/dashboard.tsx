import Link from "next/link";
import type { ReactNode } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { previewRoleQuery, readSampleRole, sampleRoles, type SampleRole } from "./preview";
import styles from "./dashboard.module.css";
import { tr } from "@/lib/i18n";

export function DashboardShell({
  current, role, children,
}: {
  current: "overview" | "requests";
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
        <nav className={styles.nav} aria-label={tr("Điều hướng", "Navigation")}>
          <Link href={`/overview${search}`} aria-current={current === "overview" ? "page" : undefined}>Overview</Link>
          <Link href={`/requests${search}`} aria-current={current === "requests" ? "page" : undefined}>Request Traces</Link>
        </nav>
      </aside>
      <main className={styles.main}>{children}</main>
    </div>
  );
}

export function PreviewRoleSelect({ role, onChange }: { role: SampleRole; onChange: (role: SampleRole) => void }) {
  return (
    <label className={styles.field}>
      {tr("Vai trò mẫu", "Sample role")}{" "}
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
  const names = useDisplayNames();
  const missingModel = values.model_id && !names.modelIds.includes(values.model_id);
  return (
    <>
      <label className={styles.field}>
        {tr("Ứng dụng", "Application")}{" "}
        <select value={values.application_id} onChange={(event) => onChange("application_id", event.target.value)}>
          <option value="">{tr("Ứng dụng được cấp quyền", "Permitted applications")}</option>
          {apps.map((id) => <option key={id} value={id}>{names.app(id)}</option>)}
        </select>
      </label>
      <label className={styles.field}>
        Model
        <select value={values.model_id} onChange={(event) => onChange("model_id", event.target.value)}>
          <option value="">{tr("Mọi model", "All models")}</option>
          {missingModel && <option value={values.model_id}>{values.model_id}</option>}
          {names.modelIds.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
        </select>
      </label>
      <label className={styles.field}>
        {tr("Từ ngày (UTC)", "From date (UTC)")}{" "}
        <input type="date" value={values.from} onChange={(event) => onChange("from", event.target.value)} />
      </label>
      <label className={styles.field}>
        {tr("Đến trước ngày (UTC)", "Before date (UTC)")}{" "}
        <input type="date" value={values.to} onChange={(event) => onChange("to", event.target.value)} />
      </label>
      {children}
    </>
  );
}
