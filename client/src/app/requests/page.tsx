"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useEffectEvent, useState } from "react";
import {
  getRequestHistory, getRequestTrace, ObservabilityHttpError, requestHistoryHref, requestTraceHref,
  type RequestLocation, type RequestStatus,
} from "@/lib/observability";
import { DashboardShell, FilterFields, PreviewRoleSelect } from "../_observability/dashboard";
import { requestStatus } from "../_observability/format";
import { previewEnabled, previewRoleQuery, readSampleRole, sampleRoles } from "../_observability/preview";
import { RequestTable } from "../_observability/request-table";
import styles from "../_observability/dashboard.module.css";
import { TraceDetail } from "./trace-detail";
import traceStyles from "./requests.module.css";

type ReadResult<T> = { key: string } & ({ data: T } | { error: number | "network" });

function useRequestData<T>(key: string | null, read: (signal: AbortSignal) => Promise<T>) {
  const [result, setResult] = useState<ReadResult<T>>();
  const [retryCount, setRetryCount] = useState(0);
  const attemptKey = key === null ? null : JSON.stringify([key, retryCount]);
  const readCurrent = useEffectEvent(read);

  useEffect(() => {
    if (attemptKey === null) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    readCurrent(signal).then((data) => {
      if (!controller.signal.aborted) setResult({ key: attemptKey, data });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) {
        setResult({ key: attemptKey, error: error instanceof ObservabilityHttpError ? error.status : "network" });
      }
    });
    return () => controller.abort();
  }, [attemptKey]);

  return {
    result: result?.key === attemptKey ? result : undefined,
    retry: () => setRetryCount((count) => count + 1),
  };
}

function readStatus(value: string | null): RequestStatus | undefined {
  return value === "success" || value === "error" || value === "cancelled" ? value : undefined;
}

export default function RequestsPage() {
  return <Suspense fallback={<p role="status">Đang mở Request Traces…</p>}><RequestTraces /></Suspense>;
}

function RequestTraces() {
  const search = useSearchParams();
  const role = readSampleRole(search.get("role"));
  const apps: readonly string[] = sampleRoles[role].apps;
  const application_id = search.get("application_id") || undefined;
  const model_id = search.get("model_id") || undefined;
  const from = search.get("from") || undefined;
  const to = search.get("to") || undefined;
  const status = readStatus(search.get("status"));
  const cursor = search.get("cursor") || undefined;
  const requestId = search.get("request_id") || undefined;
  const location: RequestLocation = {
    application_id, model_id, from, to, status, cursor, role: previewRoleQuery(role),
  };
  const validWindow = !from || !to || from < to;
  const history = useRequestData(previewEnabled && validWindow ? requestHistoryHref(location) : null,
    (signal) => getRequestHistory(role, { application_id, model_id, from, to, status, cursor, limit: 3 }, signal),
  );
  const detail = useRequestData(previewEnabled && requestId ? JSON.stringify([role, requestId]) : null,
    (signal) => getRequestTrace(role, requestId ?? "", signal),
  );
  const update = (fields: Partial<RequestLocation>) => window.history.pushState(
    null, "", requestHistoryHref({ ...location, request_id: requestId, cursor: undefined, ...fields }),
  );
  const goToPage = (target?: string) => requestHistoryHref({ ...location, cursor: target, request_id: requestId });
  const historyResult = history.result;
  const page = historyResult && "data" in historyResult ? historyResult.data : null;

  return (
    <DashboardShell current="requests" role={role}>
      <header className={styles.header}>
        <div>
          <h1>Request Traces</h1>
          <p>Tra cứu request và theo dõi từng lượt gọi model</p>
        </div>
        {previewEnabled && (
          <PreviewRoleSelect role={role} onChange={(value) => update({
            role: previewRoleQuery(value), application_id: undefined,
          })} />
        )}
      </header>

      {!previewEnabled ? (
        <p className={styles.notice}>Request Traces cần phiên Dashboard do F02 cấp.</p>
      ) : (
        <>
          <section className={styles.filters} aria-label="Bộ lọc Request Traces">
            <FilterFields
              apps={apps}
              values={{ application_id: application_id ?? (apps.length === 1 ? apps[0] : ""),
                model_id: model_id ?? "", from: from ?? "", to: to ?? "" }}
              onChange={(field, value) => update({ [field]: value || undefined })}
            >
              <label className={styles.field}>
                Trạng thái
                <select value={status ?? ""} onChange={(event) => update({ status: readStatus(event.target.value) })}>
                  <option value="">Mọi trạng thái</option>
                  {Object.entries(requestStatus).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
              </label>
            </FilterFields>
          </section>

          <div className={traceStyles.split}>
            <section id="trace-list" className={styles.panel} aria-labelledby="trace-list-heading">
              <div className={styles.panelHeading}>
                <h2 id="trace-list-heading">Lịch sử request</h2>
                <Link className={styles.requestLink} href={`/requests/playground-sample${role === "admin" ? "" : `?role=${role}`}`}>
                  Playground mẫu
                </Link>
              </div>
              {!validWindow && <p className={styles.empty} role="alert">Chọn ngày bắt đầu trước ngày kết thúc.</p>}
              {validWindow && !historyResult && <p className={styles.empty} role="status">Đang tải lịch sử…</p>}
              {validWindow && historyResult && "error" in historyResult && (
                <div className={styles.empty} role="alert">
                  {historyResult.error === 404 ? "Không tìm thấy ứng dụng." : "Không tải được lịch sử. "}
                  {historyResult.error !== 404 && <button className={styles.textButton} onClick={history.retry}>Tải lại</button>}
                </div>
              )}
              {validWindow && page && (
                <>
                  <RequestTable rows={page.items} label="Bảng lịch sử request" compact
                    selectedId={requestId} requestHref={(id) => requestTraceHref(id, location)} />
                  {(cursor || page.next_cursor) && (
                    <nav className={traceStyles.pagination} aria-label="Phân trang lịch sử request">
                      {cursor && <Link href={goToPage()} scroll={false} className={styles.requestLink}>Trang đầu</Link>}
                      {page.next_cursor && <Link href={goToPage(page.next_cursor)} scroll={false} className={styles.requestLink}>Trang sau</Link>}
                    </nav>
                  )}
                </>
              )}
            </section>
            <TraceDetail selectedId={requestId} result={detail.result} retry={detail.retry}
              closeHref={requestHistoryHref(location)} />
          </div>
        </>
      )}
    </DashboardShell>
  );
}
