"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useEffectEvent, useState } from "react";
import {
  attemptErrorCodes, attemptStatuses, requestErrorCodes, getRequestHistory, getRequestTrace, ObservabilityHttpError, requestHistoryHref, requestTraceHref,
  safetyFlagLabels, safetyFlags,
  type RequestLocation, type RequestStatus,
} from "@/lib/observability";
import { useDisplayNames } from "@/components/DisplayNames";
import { Icon } from "@/components/icons";
import { ErrorNote, FilterToolbar, PageHeader, StatusBadge, btnGhost } from "@/components/ui";
import { getToken } from "@/lib/f02Api";
import { useReadableApps } from "../_observability/use-readable-apps";
import { requestStatus } from "../_observability/format";
import { RequestTable } from "../_observability/request-table";
import { TraceDetail } from "./trace-detail";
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
  return <Suspense fallback={<p role="status" className="text-sm text-[var(--muted)]">{tr("Đang mở Request Traces…", "Opening Request Traces…")}</p>}><RequestTraces /></Suspense>;
}

const ctrlCls = "h-[34px] rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)]";

function RequestTraces() {
  const search = useSearchParams();
  const names = useDisplayNames();
  const token = getToken();
  const apps = useReadableApps();
  const [moreOpen, setMoreOpen] = useState(false);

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

  const filters = {
    application_id, model_id, from, to, status, cursor, fallback_used, error_code,
    attempt_status, attempt_error_code, safety_flag,
  };
  const location: RequestLocation = filters;
  const validWindow = !from || !to || from < to;
  const history = useRequestData(
    token && validWindow ? JSON.stringify([token, requestHistoryHref(location)]) : null,
    (signal) => getRequestHistory(token ?? "", filters, signal),
  );
  const detail = useRequestData(
    token && requestId ? JSON.stringify([token, requestId]) : null,
    (signal) => getRequestTrace(token ?? "", requestId ?? "", signal),
  );

  const update = (fields: Partial<RequestLocation>) => window.history.pushState(
    null, "", requestHistoryHref({ ...location, request_id: requestId, cursor: undefined, ...fields }),
  );
  const goToPage = (target?: string) => requestHistoryHref({ ...location, cursor: target, request_id: requestId });
  const historyResult = history.result;
  const page = historyResult && "data" in historyResult ? historyResult.data : null;

  const advancedCount = [error_code, attempt_status, attempt_error_code, safety_flag, from, to].filter((v) => v !== undefined).length;
  const missingModel = model_id && !names.modelIds.includes(model_id);

  // Quick View tabs: All | Success | Fallback | Error | Safety
  const quickMode =
    safety_flag === "prompt_injection" ? "safety"
      : fallback_used === true ? "fallback"
        : status === "error" ? "error"
          : status === "success" ? "success"
            : "all";

  const selectedIndex = page && requestId ? page.items.findIndex((i) => i.id === requestId) : -1;
  const openTrace = (id: string) => window.history.pushState(null, "", requestTraceHref(id, location));
  const onPrev = selectedIndex > 0 && page ? () => openTrace(page.items[selectedIndex - 1].id) : undefined;
  const onNext = selectedIndex >= 0 && page && selectedIndex < page.items.length - 1 ? () => openTrace(page.items[selectedIndex + 1].id) : undefined;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Request Traces"
        subtitle={tr("Tra cứu request, luồng định tuyến Jev và chi tiết từng lượt gọi model", "Search requests, Jev routing decisions, and per-attempt telemetry")}
      >
        <div role="tablist" aria-label={tr("Lọc nhanh trạng thái", "Quick status filter")} className="inline-flex h-[34px] items-center rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-0.5 text-xs shadow-[var(--shadow-xs)]">
          {[
            { id: "all", label: tr("Tất cả", "All"), patch: { status: undefined, fallback_used: undefined, safety_flag: undefined } },
            { id: "success", label: tr("Thành công", "Success"), patch: { status: "success" as const, fallback_used: undefined, safety_flag: undefined } },
            { id: "fallback", label: "Fallback", patch: { status: undefined, fallback_used: true, safety_flag: undefined } },
            { id: "error", label: tr("Lỗi", "Errors"), patch: { status: "error" as const, fallback_used: undefined, safety_flag: undefined } },
            { id: "safety", label: "Safety", patch: { status: undefined, fallback_used: undefined, safety_flag: "prompt_injection" as const } },
          ].map((tab) => {
            const active = quickMode === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => update(tab.patch)}
                className={`cursor-pointer rounded-md px-2.5 py-1 font-medium transition ${active ? "bg-[var(--surface)] font-semibold text-[var(--ink)] shadow-[var(--shadow-xs)]" : "text-[var(--muted)] hover:text-[var(--ink)]"}`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      </PageHeader>

      {/* Compact LiteLLM-style Toolbar */}
      <FilterToolbar
        right={
          <div className="flex items-center gap-2">
            {page && <span>{page.items.length} {tr("kết quả", "results")}</span>}
            <button type="button" className={`${btnGhost} h-8 px-2.5 text-xs`} onClick={history.retry}>
              {tr("Làm mới", "Refresh")}
            </button>
          </div>
        }
      >
        <select
          aria-label={tr("Ứng dụng", "Application")}
          className={ctrlCls}
          value={application_id ?? ""}
          onChange={(e) => update({ application_id: e.target.value || undefined })}
        >
          <option value="">{tr("Ứng dụng được cấp quyền", "Permitted applications")}</option>
          {apps.map((id) => <option key={id} value={id}>{names.app(id)}</option>)}
        </select>

        <select
          aria-label="Model"
          className={ctrlCls}
          value={model_id ?? ""}
          onChange={(e) => update({ model_id: e.target.value || undefined })}
        >
          <option value="">{tr("Mọi model", "All models")}</option>
          {missingModel && <option value={model_id}>{model_id}</option>}
          {names.modelIds.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
        </select>

        <select
          aria-label="Fallback"
          className={ctrlCls}
          value={fallback_used === undefined ? "" : String(fallback_used)}
          onChange={(e) => update({ fallback_used: e.target.value === "" ? undefined : e.target.value === "true" })}
        >
          <option value="">{tr("Mọi fallback", "All fallback")}</option>
          <option value="true">{tr("Đã fallback", "Used fallback")}</option>
          <option value="false">{tr("Không fallback", "No fallback")}</option>
        </select>

        <button
          type="button"
          className={`${btnGhost} h-[34px] text-xs`}
          aria-expanded={moreOpen}
          onClick={() => setMoreOpen((v) => !v)}
        >
          <Icon name="sliders" className="h-3.5 w-3.5" />
          <span>{tr("Bộ lọc nâng cao", "More filters")}</span>
          {advancedCount > 0 && <StatusBadge tone="brand">{advancedCount}</StatusBadge>}
        </button>

        {(application_id || model_id || status || fallback_used !== undefined || advancedCount > 0) && (
          <button
            type="button"
            className="cursor-pointer text-xs font-medium text-[var(--brand)] underline underline-offset-4"
            onClick={() =>
              update({
                application_id: undefined, model_id: undefined, from: undefined, to: undefined,
                status: undefined, fallback_used: undefined, error_code: undefined,
                attempt_status: undefined, attempt_error_code: undefined, safety_flag: undefined,
              })
            }
          >
            {tr("Xóa lọc", "Clear all")}
          </button>
        )}
      </FilterToolbar>

      {(moreOpen || advancedCount > 0) && (
        <div className="grid grid-cols-1 gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 text-xs shadow-[var(--shadow-xs)] sm:grid-cols-2 lg:grid-cols-6">
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Từ ngày (UTC)", "From (UTC)")}
            <input type="date" className={`${ctrlCls} min-w-0 w-full`} value={from ?? ""} onChange={(e) => update({ from: e.target.value || undefined })} />
          </label>
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Đến trước (UTC)", "Before (UTC)")}
            <input type="date" className={`${ctrlCls} min-w-0 w-full`} value={to ?? ""} onChange={(e) => update({ to: e.target.value || undefined })} />
          </label>
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Mã lỗi request", "Request error code")}
            <select className={ctrlCls} value={error_code ?? ""} onChange={(e) => update({ error_code: readOption(requestErrorCodes, e.target.value) })}>
              <option value="">{tr("Mọi mã lỗi", "All error codes")}</option>
              {requestErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Trạng thái lượt gọi", "Call status")}
            <select className={ctrlCls} value={attempt_status ?? ""} onChange={(e) => update({ attempt_status: readOption(attemptStatuses, e.target.value) })}>
              <option value="">{tr("Mọi trạng thái", "All statuses")}</option>
              {attemptStatuses.map((id) => <option key={id} value={id}>{attemptLabels[id]}</option>)}
            </select>
          </label>
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Mã lỗi lượt gọi", "Call error code")}
            <select className={ctrlCls} value={attempt_error_code ?? ""} onChange={(e) => update({ attempt_error_code: readOption(attemptErrorCodes, e.target.value) })}>
              <option value="">{tr("Mọi mã lỗi", "All error codes")}</option>
              {attemptErrorCodes.map((code) => <option key={code}>{code}</option>)}
            </select>
          </label>
          <label className="grid gap-1 font-medium text-[var(--muted)]">
            {tr("Cờ an toàn", "Safety flags")}
            <select className={ctrlCls} value={safety_flag ?? ""} onChange={(e) => update({ safety_flag: readOption(safetyFlags, e.target.value) })}>
              <option value="">{tr("Mọi request", "All requests")}</option>
              {safetyFlags.map((flag) => <option key={flag} value={flag}>{safetyFlagLabels[flag]}</option>)}
            </select>
          </label>
        </div>
      )}

      {/* Full-width Request History Table */}
      <section id="trace-list" aria-labelledby="trace-list-heading" className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)]">
        <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-3">
          <h2 id="trace-list-heading" className="text-sm font-semibold">{tr("Lịch sử request", "Request history")}</h2>
          <span className="text-xs text-[var(--muted)]">{tr("Bấm vào Request ID để mở timeline chi tiết", "Click a Request ID to open trace timeline")}</span>
        </div>

        {!validWindow && <div className="p-4"><ErrorNote message={tr("Chọn ngày bắt đầu trước ngày kết thúc.", "Choose a start date before the end date.")} /></div>}
        {validWindow && !historyResult && <p className="p-6 text-sm text-[var(--muted)]" role="status">{tr("Đang tải lịch sử…", "Loading history…")}</p>}
        {validWindow && historyResult && "error" in historyResult && (
          <div className="p-6 text-sm text-[var(--error)]" role="alert">
            {historyResult.error === 404 ? tr("Không tìm thấy ứng dụng.", "Application not found.") : tr("Không tải được lịch sử. ", "Could not load history. ")}
            {historyResult.error !== 404 && <button className="ml-2 font-semibold underline" onClick={history.retry}>{tr("Tải lại", "Reload")}</button>}
          </div>
        )}
        {validWindow && page && (
          <>
            <RequestTable
              rows={page.items}
              label={tr("Bảng lịch sử request", "Request history table")}
              selectedId={requestId}
              requestHref={(id) => requestTraceHref(id, location)}
            />
            {(cursor || page.next_cursor) && (
              <nav className="flex flex-wrap justify-end gap-3 border-t border-[var(--line)] px-4 py-3 text-xs" aria-label={tr("Phân trang lịch sử request", "Request history pagination")}>
                {cursor && <Link href={goToPage()} scroll={false} className="font-semibold text-[var(--brand)] underline underline-offset-4">{tr("Trang đầu", "First page")}</Link>}
                {page.next_cursor && <Link href={goToPage(page.next_cursor)} scroll={false} className="font-semibold text-[var(--brand)] underline underline-offset-4">{tr("Trang sau →", "Next page →")}</Link>}
              </nav>
            )}
          </>
        )}
      </section>

      {requestId && (
        <TraceDetail
          selectedId={requestId}
          result={detail.result}
          retry={detail.retry}
          closeHref={requestHistoryHref(location)}
          onPrev={onPrev}
          onNext={onNext}
        />
      )}
    </div>
  );
}
