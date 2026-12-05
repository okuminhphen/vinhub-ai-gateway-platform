"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { EvaluationHttpError, getAppEvaluationReport, type ReportProjection, type ReportQuery } from "@/lib/evaluations";
import { useSessionUser } from "@/components/AppShell";
import { ApplicationName } from "@/components/DisplayNames";
import { getToken } from "@/lib/f02Api";
import dashboard from "../_observability/dashboard.module.css";
import { utcTime } from "../_observability/format";
import styles from "./evaluation.module.css";
import { sharedAccess } from "./report-access";
import { ReportResults } from "./report-results";
import { kindName } from "./run-setup";
import { errorMessage } from "./use-run-history";
import { tr } from "@/lib/i18n";

const defaultQuery: ReportQuery = { group_by: "task_type" };
const unavailableMessage = () => tr("Không tìm thấy báo cáo hoặc bạn chưa được chia sẻ quyền xem.", "Report not found, or it has not been shared with you.");

export function SharedEvaluationPage({ appId, reportId }: { appId: string; reportId: string }) {
  const user = useSessionUser();
  const token = getToken();
  if (!user || !token) return null;

  return <div className={styles.stack}>
    <header className={dashboard.header}>
      <div><h1>{tr("Báo cáo được chia sẻ", "Shared report")}</h1><p>{tr("Kết quả đánh giá của ứng dụng được cấp quyền", "Evaluation results for permitted applications")}</p></div>
      <span className={dashboard.status}>{tr("Chỉ đọc", "Read only")}</span>
    </header>
    <SharedReport key={user.id} token={token} appId={appId} reportId={reportId} />
  </div>;
}

type Read = { key: string; report?: ReportProjection; error?: string; unavailable?: boolean };

function SharedReport({ token, appId, reportId }: { token: string; appId: string; reportId: string }) {
  const [query, setQuery] = useState(defaultQuery);
  const [retry, setRetry] = useState(0);
  const [read, setRead] = useState<Read>();
  const key = JSON.stringify([query, retry]);
  const access = useMemo(() => sharedAccess(token, appId, reportId), [token, appId, reportId]);
  const markUnavailable = useCallback(() => { setRead({ key, unavailable: true }); }, [key]);

  useEffect(() => {
    const controller = new AbortController();
    async function load() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
        const report = await getAppEvaluationReport(token, appId, reportId, query, signal);
        if (controller.signal.aborted) return;
        if (!report.is_app_projection || report.application_ids.length !== 1 || report.application_ids[0] !== appId) {
          setRead({ key, unavailable: true });
          return;
        }
        setRead({ key, report });
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof EvaluationHttpError && error.status === 404) setRead({ key, unavailable: true });
        else setRead({ key, error: errorMessage(error) });
      }
    }
    void load();
    return () => controller.abort();
  }, [appId, key, query, reportId, token]);

  useEffect(() => {
    function onVisibility() {
      if (document.visibilityState === "visible") setRetry((value) => value + 1);
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => document.removeEventListener("visibilitychange", onVisibility);
  }, []);

  const current = read?.key === key ? read : undefined;
  if (current?.unavailable) return <div className={dashboard.notice} role="alert"><h2>{tr("Không tìm thấy báo cáo", "Report not found")}</h2><p>{unavailableMessage()}</p></div>;
  if (current?.error) return <div className={dashboard.notice} role="alert">
    <p>{current.error}</p><button className={dashboard.textButton} type="button" onClick={() => setRetry(retry + 1)}>{tr("Tải lại báo cáo", "Reload report")}</button>
  </div>;

  const report = current?.report ?? read?.report;
  if (!report) return <p className={dashboard.notice} role="status">{tr("Đang tải báo cáo…", "Loading report…")}</p>;

  return <div className={styles.workspace}>
    <section className={dashboard.panel} aria-label={tr("Thông tin báo cáo", "Report information")}>
      <div className={dashboard.panelHeading}><h2>{tr("Báo cáo đang xem", "Current report")}</h2><span>{kindName[report.kind]}</span></div>
      <dl className={`${styles.body} ${styles.versions}`}>
        <div><dt>{tr("Ứng dụng", "Application")}</dt><dd><ApplicationName id={report.application_ids[0]} /></dd></div>
        <div><dt>{tr("Hoàn tất", "Completed")}</dt><dd>{utcTime.format(new Date(report.completed_at))} UTC</dd></div>
        <div><dt>Dataset</dt><dd>{report.dataset_id}/{report.dataset_version}</dd></div>
        <div><dt>Rubric</dt><dd>{report.rubric_version}</dd></div>
      </dl>
    </section>
    <div className={styles.stack}>
      <ReportResults access={access} report={report} query={query} onQuery={setQuery} loading={!current} onUnavailable={markUnavailable} />
    </div>
  </div>;
}
