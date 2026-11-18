import Link from "next/link";
import { useState } from "react";
import { revokeEvaluationShare, shareEvaluationReport } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import styles from "./evaluation.module.css";
import { errorMessage } from "./use-run-history";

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
  return <section className={dashboard.panel} aria-label="Chia sẻ báo cáo">
    <div className={dashboard.panelHeading}><h2>Chia sẻ báo cáo</h2></div>
    <div className={styles.body}>
      <div className={dashboard.filters}>
        <label className={dashboard.field}>Ứng dụng nhận báo cáo
          <select value={chosen} disabled={pending} onChange={(event) => { setChosen(event.target.value); setError(undefined); }}>
            {applications.map((app) => <option key={app}>{app}</option>)}
          </select>
        </label>
        <div className={styles.actions}>
          <button type="button" disabled={pending} onClick={() => void update("shared")}>Chia sẻ</button>
          <button type="button" disabled={pending} onClick={() => void update("revoked")}>Thu hồi</button>
        </div>
      </div>
      {error && <p role="alert">{error}</p>}
      {status === "shared" && <p role="status">Đã chia sẻ cho {chosen}. <Link className={dashboard.requestLink}
        href={`/applications/${encodeURIComponent(chosen)}/evaluation-reports/${encodeURIComponent(reportId)}`}>Mở báo cáo đã chia sẻ</Link></p>}
      {status === "revoked" && <p role="status">Đã thu hồi quyền xem của {chosen}.</p>}
    </div>
  </section>;
}
