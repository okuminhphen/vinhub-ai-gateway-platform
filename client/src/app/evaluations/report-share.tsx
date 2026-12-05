import Link from "next/link";
import { useState } from "react";
import { revokeEvaluationShare, shareEvaluationReport } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import styles from "./evaluation.module.css";
import { errorMessage } from "./use-run-history";
import { tr } from "@/lib/i18n";

export function ReportShare({ token, reportId, applications }: {
  token: string;
  reportId: string;
  applications: string[];
}) {
  const [chosen, setChosen] = useState(applications[0] ?? "");
  const [updates, setUpdates] = useState<Record<string, "shared" | "revoked">>({});
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();
  const status = updates[chosen];

  async function update(action: "shared" | "revoked") {
    if (!chosen || pending) return;
    setPending(true);
    setError(undefined);
    try {
      const signal = AbortSignal.timeout(15_000);
      if (action === "shared") await shareEvaluationReport(token, reportId, chosen, signal);
      else await revokeEvaluationShare(token, reportId, chosen, signal);
      setUpdates((current) => ({ ...current, [chosen]: action }));
    } catch (error) {
      setError(errorMessage(error));
    } finally {
      setPending(false);
    }
  }

  if (!applications.length) return null;
  return <section className={dashboard.panel} aria-label={tr("Chia sẻ báo cáo", "Share report")}>
    <div className={dashboard.panelHeading}><h2>{tr("Chia sẻ báo cáo", "Share report")}</h2></div>
    <div className={styles.body}>
      <div className={dashboard.filters}>
        <label className={dashboard.field}>{tr("Ứng dụng nhận báo cáo", "Application receiving the report")}{" "}
          <select value={chosen} disabled={pending} onChange={(event) => { setChosen(event.target.value); setError(undefined); }}>
            {applications.map((app) => <option key={app}>{app}</option>)}
          </select>
        </label>
        <div className={styles.actions}>
          <button type="button" disabled={pending} onClick={() => void update("shared")}>{tr("Chia sẻ", "Share")}</button>
          <button type="button" disabled={pending} onClick={() => void update("revoked")}>{tr("Thu hồi", "Revoke")}</button>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {status === "shared" && <p role="status">{tr("Đã chia sẻ cho", "Shared with")}{" "}{chosen}. <Link className={dashboard.requestLink}
        href={`/applications/${encodeURIComponent(chosen)}/evaluation-reports/${encodeURIComponent(reportId)}`}>{tr("Mở báo cáo đã chia sẻ", "Open shared report")}</Link></p>}
      {status === "revoked" && <p role="status">{tr("Đã thu hồi quyền xem của", "Revoked access for")}{" "}{chosen}.</p>}
    </div>
  </section>;
}
