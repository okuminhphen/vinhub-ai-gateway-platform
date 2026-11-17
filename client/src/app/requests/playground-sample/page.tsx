import Link from "next/link";
import { notFound } from "next/navigation";
import { requestTraceHref } from "@/lib/observability";
import { DashboardShell } from "../../_observability/dashboard";
import { previewEnabled, previewRoleQuery, readSampleRole } from "../../_observability/preview";
import styles from "../../_observability/dashboard.module.css";

const sampleRequestId = "req_001";

export default async function PlaygroundSamplePage({ searchParams }: PageProps<"/requests/playground-sample">) {
  if (!previewEnabled) notFound();
  const { role: roleParam } = await searchParams;
  const role = readSampleRole(typeof roleParam === "string" ? roleParam : null);

  return (
    <DashboardShell current="requests" role={role}>
      <header className={styles.header}>
        <div>
          <h1>Playground mẫu</h1>
          <p>Liên kết Request ID từ một kết quả mẫu</p>
        </div>
      </header>
      <section className={styles.notice} aria-label="Kết quả Playground mẫu">
        <Link href={requestTraceHref(sampleRequestId, { role: previewRoleQuery(role) })} className={styles.requestLink}>
          Xem trace của <code>{sampleRequestId}</code>
        </Link>
      </section>
    </DashboardShell>
  );
}
