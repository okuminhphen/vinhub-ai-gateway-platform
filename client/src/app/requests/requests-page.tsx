"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useEffectEvent, useState } from "react";
import {
  attemptErrorCodes, attemptStatuses, requestErrorCodes, getRequestHistory, getRequestTrace, ObservabilityHttpError, requestHistoryHref, requestTraceHref,
  safetyFlagLabels, safetyFlags,
  type RequestLocation, type RequestStatus,
} from "@/lib/observability";
import { getToken } from "@/lib/f02Api";
import { FilterFields } from "../_observability/dashboard";
import { useReadableApps } from "../_observability/use-readable-apps";
import { requestStatus } from "../_observability/format";
import { RequestTable } from "../_observability/request-table";
import styles from "../_observability/dashboard.module.css";
import { TraceDetail } from "./trace-detail";
import traceStyles from "./requests.module.css";
import { tr } from "@/lib/i18n";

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

function readOption<T extends string>(options: readonly T[], value: string | null): T | undefined {
  return options.find((option) => option === value);
}

const attemptLabels = { ...requestStatus, timeout: "Timeout" };

function readStatus(value: string | null): RequestStatus | undefined {
  return value === "success" || value === "error" || value === "cancelled" ? value : undefined;
}

export default function RequestsPage() {
  return <Suspense fallback={<p role="status">{tr("Đang mở Request Traces…", "Opening Request Traces…")}</p>}><RequestTraces /></Suspense>;
}

function RequestTraces() {
  const search = useSearchParams();
  const token = getToken();
  const apps = useReadableApps();
  const application_id = search.get("application_id") || undefined;
  const model_id = search.get("model_id") || undefined;
  const from = search.get("from") || undefined;
  const to = search.get("to") || undefined;
  const status = readStatus(search.get("status"));
  const cursor = search.get("cursor") || undefined;
  const fallback = search.get("fallback_used");
  const fallback_used = fallback === "true" ? true : fallback === "false" ? false : undefined;
  const error_code = readOption(requestErrorCodes, search.get("error_code"));
  const attempt_status = readOption(attemptStatuses, search.get("attempt_status"));
  const attempt_error_code = readOption(attemptErrorCodes, search.get("attempt_error_code"));
  const safety_flag = readOption(safetyFlags, search.get("safety_flag"));
  const requestId = search.get("request_id") || undefined;
  const filters = { application_id, model_id, from, to, status, cursor, fallback_used, error_code,
    attempt_status, attempt_error_code, safety_flag };
  const location: RequestLocation = filters;
  const validWindow = !from || !to || from < to;
  const history = useRequestData(token && validWindow ? JSON.stringify([token, requestHistoryHref(location)]) : null,
    (signal) => getRequestHistory(token ?? "", filters, signal),
  );
  const detail = useRequestData(token && requestId ? JSON.stringify([token, requestId]) : null,
    (signal) => getRequestTrace(token ?? "", requestId ?? "", signal),
  );
  const update = (fields: Partial<RequestLocation>) => window.history.pushState(
    null, "", requestHistoryHref({ ...location, request_id: requestId, cursor: undefined, ...fields }),
  );
  const goToPage = (target?: string) => requestHistoryHref({ ...location, cursor: target, request_id: requestId });
  const historyResult = history.result;
  const page = historyResult && "data" in historyResult ? historyResult.data : null;

  const advancedCount = [status, fallback_used, error_code, attempt_status, attempt_error_code, safety_flag].filter((v) => v !== undefined).length;

  return (
    <div className={styles.content}>
      <header className={styles.header}>
        <div>
          <h1>Request Traces</h1>
          <p>{tr("Tra cứu request và theo dõi từng lượt gọi model", "Search requests and follow each model call")}</p>
        </div>
      </header>

      <section className={styles.filters} aria-label={tr("Bộ lọc Request Traces", "Request Traces filters")}>
        <FilterFields
          apps={apps}
          values={{ application_id: application_id ?? "",
            model_id: model_id ?? "", from: from ?? "", to: to ?? "" }}
          onChange={(field, value) => update({ [field]: value || undefined })}
        >
          <details className={styles.moreFilters} open={advancedCount > 0}>
            <summary>{tr("Bộ lọc nâng cao", "More filters")}{advancedCount > 0 ? ` (${advancedCount})` : ""}</summary>
            <div>
          <label className={styles.field}>
            {tr("Trạng thái request", "Request status")}{" "}
            <select value={status ?? ""} onChange={(event) => update({ status: readStatus(event.target.value) })}>
              <option value="">{tr("Mọi trạng thái", "All statuses")}</option>
              {Object.entries(requestStatus).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Fallback
            <select value={fallback_used === undefined ? "" : String(fallback_used)}
              onChange={(event) => update({ fallback_used: event.target.value === "" ? undefined : event.target.value === "true" })}>
              <option value="">{tr("Mọi request", "All requests")}</option>
              <option value="true">{tr("Đã fallback", "Used fallback")}</option>
              <option value="false">{tr("Không fallback", "No fallback")}</option>
            </select>
          </label>
          <label className={styles.field}>
            {tr("Mã lỗi request", "Request error code")}{" "}
            <select value={error_code ?? ""} onChange={(event) => update({ error_code: readOption(requestErrorCodes, event.target.value) })}>
              <option value="">{tr("Mọi mã lỗi", "All error codes")}</option>
              {requestErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            {tr("Trạng thái lượt gọi", "Call status")}{" "}
            <select value={attempt_status ?? ""} onChange={(event) => update({ attempt_status: readOption(attemptStatuses, event.target.value) })}>
              <option value="">{tr("Mọi trạng thái", "All statuses")}</option>
              {attemptStatuses.map((id) => <option key={id} value={id}>{attemptLabels[id]}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            {tr("Mã lỗi lượt gọi", "Call error code")}{" "}
            <select value={attempt_error_code ?? ""}
              onChange={(event) => update({ attempt_error_code: readOption(attemptErrorCodes, event.target.value) })}>
              <option value="">{tr("Mọi mã lỗi", "All error codes")}</option>
              {attemptErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            {tr("Cờ an toàn", "Safety flags")}{" "}
            <select value={safety_flag ?? ""} onChange={(event) => update({ safety_flag: readOption(safetyFlags, event.target.value) })}>
              <option value="">{tr("Mọi request", "All requests")}</option>
              {safetyFlags.map((flag) => <option key={flag} value={flag}>{safetyFlagLabels[flag]}</option>)}
            </select>
          </label>
            </div>
          </details>
        </FilterFields>
      </section>

      <div className={requestId ? traceStyles.split : undefined}>
        <section id="trace-list" className={styles.panel} aria-labelledby="trace-list-heading">
          <div className={styles.panelHeading}>
            <h2 id="trace-list-heading">{tr("Lịch sử request", "Request history")}</h2>
          </div>
          {!validWindow && <p className={styles.empty} role="alert">{tr("Chọn ngày bắt đầu trước ngày kết thúc.", "Choose a start date before the end date.")}</p>}
          {validWindow && !historyResult && <p className={styles.empty} role="status">{tr("Đang tải lịch sử…", "Loading history…")}</p>}
          {validWindow && historyResult && "error" in historyResult && (
            <div className={styles.empty} role="alert">
              {historyResult.error === 404 ? tr("Không tìm thấy ứng dụng.", "Application not found.") : tr("Không tải được lịch sử. ", "Could not load history. ")}
              {historyResult.error !== 404 && <button className={styles.textButton} onClick={history.retry}>{tr("Tải lại", "Reload")}</button>}
            </div>
          )}
          {validWindow && page && (
            <>
              <RequestTable rows={page.items} label={tr("Bảng lịch sử request", "Request history table")} compact={Boolean(requestId)}
                selectedId={requestId} requestHref={(id) => requestTraceHref(id, location)} />
              {(cursor || page.next_cursor) && (
                <nav className={traceStyles.pagination} aria-label={tr("Phân trang lịch sử request", "Request history pagination")}>
                  {cursor && <Link href={goToPage()} scroll={false} className={styles.requestLink}>{tr("Trang đầu", "First page")}</Link>}
                  {page.next_cursor && <Link href={goToPage(page.next_cursor)} scroll={false} className={styles.requestLink}>{tr("Trang sau", "Next page")}</Link>}
                </nav>
              )}
            </>
          )}
        </section>
        {requestId && <TraceDetail selectedId={requestId} result={detail.result} retry={detail.retry}
          closeHref={requestHistoryHref(location)} />}
      </div>
    </div>
  );
}
