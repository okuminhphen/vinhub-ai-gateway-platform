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
  return <Suspense fallback={<p role="status">Đang mở Request Traces…</p>}><RequestTraces /></Suspense>;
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

  return (
    <div className={styles.content}>
      <header className={styles.header}>
        <div>
          <h1>Request Traces</h1>
          <p>Tra cứu request và theo dõi từng lượt gọi model</p>
        </div>
      </header>

      <section className={styles.filters} aria-label="Bộ lọc Request Traces">
        <FilterFields
          apps={apps}
          values={{ application_id: application_id ?? "",
            model_id: model_id ?? "", from: from ?? "", to: to ?? "" }}
          onChange={(field, value) => update({ [field]: value || undefined })}
        >
          <label className={styles.field}>
            Trạng thái request
            <select value={status ?? ""} onChange={(event) => update({ status: readStatus(event.target.value) })}>
              <option value="">Mọi trạng thái</option>
              {Object.entries(requestStatus).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Fallback
            <select value={fallback_used === undefined ? "" : String(fallback_used)}
              onChange={(event) => update({ fallback_used: event.target.value === "" ? undefined : event.target.value === "true" })}>
              <option value="">Mọi request</option>
              <option value="true">Đã fallback</option>
              <option value="false">Không fallback</option>
            </select>
          </label>
          <label className={styles.field}>
            Mã lỗi request
            <select value={error_code ?? ""} onChange={(event) => update({ error_code: readOption(requestErrorCodes, event.target.value) })}>
              <option value="">Mọi mã lỗi</option>
              {requestErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Trạng thái lượt gọi
            <select value={attempt_status ?? ""} onChange={(event) => update({ attempt_status: readOption(attemptStatuses, event.target.value) })}>
              <option value="">Mọi trạng thái</option>
              {attemptStatuses.map((id) => <option key={id} value={id}>{attemptLabels[id]}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Mã lỗi lượt gọi
            <select value={attempt_error_code ?? ""}
              onChange={(event) => update({ attempt_error_code: readOption(attemptErrorCodes, event.target.value) })}>
              <option value="">Mọi mã lỗi</option>
              {attemptErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className={styles.field}>
            Cờ an toàn
            <select value={safety_flag ?? ""} onChange={(event) => update({ safety_flag: readOption(safetyFlags, event.target.value) })}>
              <option value="">Mọi request</option>
              {safetyFlags.map((flag) => <option key={flag} value={flag}>{safetyFlagLabels[flag]}</option>)}
            </select>
          </label>
        </FilterFields>
      </section>

      <div className={traceStyles.split}>
        <section id="trace-list" className={styles.panel} aria-labelledby="trace-list-heading">
          <div className={styles.panelHeading}>
            <h2 id="trace-list-heading">Lịch sử request</h2>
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
    </div>
  );
}
