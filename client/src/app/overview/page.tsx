"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import {
  getMetricsByModel,
  getMetricsSummary,
  getRequestHistory,
  ObservabilityHttpError,
  requestHistoryHref,
  requestTraceHref,
  type MetricsFilters,
  type MetricsSummary,
  type ModelMetrics,
  type RequestHistoryItem,
} from "@/lib/observability";
import { DashboardShell, FilterFields, PreviewRoleSelect } from "../_observability/dashboard";
import { previewEnabled, previewRoleQuery, readSampleRole, sampleDates, sampleRoles } from "../_observability/preview";
import { MetricsCharts, MetricsStrip, ModelBreakdown, RecentRequests, ScopeMeasurements } from "./panels";
import { AlertsPanel } from "./alerts-panel";
import styles from "../_observability/dashboard.module.css";

type OverviewData = { summary: MetricsSummary; models: ModelMetrics[]; recent: RequestHistoryItem[] };
type OverviewResult = { key: string } & (
  | { data: OverviewData }
  | { error: string }
);

function useOverview(token: string | null, filters: MetricsFilters, valid: boolean, retry: number) {
  const { application_id, model_id, from, to } = filters;
  const key = JSON.stringify([token, application_id, model_id, from, to, retry]);
  const [result, setResult] = useState<OverviewResult>();

  useEffect(() => {
    if (!token || !valid) return;

    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    const filters = { application_id, model_id, from, to };
    Promise.all([
      getMetricsSummary(token, filters, signal),
      getMetricsByModel(token, filters, signal),
      getRequestHistory(token, { ...filters, limit: 5 }, signal),
    ]).then(([summary, models, history]) => {
      if (!controller.signal.aborted) setResult({ key, data: { summary, models, recent: history.items } });
    }).catch((error: unknown) => {
      if (controller.signal.aborted) return;
      const message = error instanceof ObservabilityHttpError && error.status === 401
        ? "Phiên xem dữ liệu không hợp lệ."
        : "Không tải được dữ liệu theo dõi. Hãy thử lại.";
      setResult({ key, error: message });
    });
    return () => controller.abort();
  }, [application_id, from, key, model_id, to, token, valid]);

  return result?.key === key ? result : undefined;
}

export default function OverviewPage() {
  return <Suspense fallback={<p role="status">Đang mở Overview…</p>}><OverviewContent /></Suspense>;
}

function OverviewContent() {
  const role = readSampleRole(useSearchParams().get("role"));
  const [filters, setFilters] = useState<Record<keyof MetricsFilters, string>>({
    application_id: "", model_id: "", ...sampleDates,
  });
  const [retry, setRetry] = useState(0);
  const apps: readonly string[] = sampleRoles[role].apps;
  const { from, to, model_id } = filters;
  const applicationId = apps.length === 1 ? apps[0] : filters.application_id;
  const query = { application_id: applicationId || undefined, model_id: model_id || undefined, from, to };
  const traceLocation = { ...query, role: previewRoleQuery(role) };
  const validWindow = Boolean(from && to && from < to);
  const result = useOverview(previewEnabled ? role : null, query, validWindow, retry);
  const data = result && "data" in result ? result.data : null;

  return (
    <DashboardShell current="overview" role={role}>
        <header className={styles.header}>
          <div>
            <h1>Overview</h1>
            <p>Hoạt động AI Gateway theo ứng dụng và model</p>
          </div>
          {previewEnabled && (
            <PreviewRoleSelect role={role} onChange={(value) => {
              window.history.replaceState(null, "", value === "admin" ? "/overview" : `/overview?role=${value}`);
              setFilters((current) => ({ ...current, application_id: "" }));
            }} />
          )}
        </header>

        {!previewEnabled ? (
          <p className={styles.notice}>Overview cần phiên Dashboard do F02 cấp.</p>
        ) : (
          <>
            <section className={styles.filters} aria-label="Bộ lọc Overview">
              <FilterFields
                values={{ ...filters, application_id: applicationId }}
                apps={apps}
                onChange={(field, value) => setFilters((current) => ({ ...current, [field]: value }))}
              />
            </section>

            {!validWindow && <p className={styles.notice} role="alert">Chọn ngày bắt đầu trước ngày kết thúc.</p>}
            {validWindow && !result && <p className={styles.notice} role="status">Đang tải dữ liệu theo dõi…</p>}
            {validWindow && result && "error" in result && (
              <div className={styles.notice} role="alert">
                {result.error} <button className={styles.textButton} onClick={() => setRetry(retry + 1)}>Tải lại</button>
              </div>
            )}
            {validWindow && data && (
              <>
                <MetricsStrip summary={data.summary} />
                <RecentRequests rows={data.recent} historyHref={requestHistoryHref(traceLocation)}
                  requestHref={(id) => requestTraceHref(id, traceLocation)} />
                <MetricsCharts summary={data.summary} from={from} to={to} />
                <AlertsPanel role={role} filters={query} apps={apps} />
                <ScopeMeasurements summary={data.summary} />
                <ModelBreakdown models={data.models} />
              </>
            )}
          </>
        )}
    </DashboardShell>
  );
}
