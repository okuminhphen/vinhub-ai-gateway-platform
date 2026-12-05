"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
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
import { useSessionUser } from "@/components/AppShell";
import { getToken } from "@/lib/f02Api";
import { FilterFields } from "../_observability/dashboard";
import { useReadableApps } from "../_observability/use-readable-apps";
import { CacheMetricsPanel, MetricsStrip, ModelBreakdown, RecentRequests, ScopeMeasurements } from "./panels";
import { CostComparisonPanel } from "./cost-comparison";
import { MetricsCharts } from "./metrics-charts";
import { overviewDates, parseUtcDay } from "./utc-days";
import { AlertsPanel } from "./alerts-panel";
import { TraceDiagnosticsPanel } from "./trace-diagnostics-panel";
import { GettingStarted } from "./getting-started";
import styles from "../_observability/dashboard.module.css";
import { tr } from "@/lib/i18n";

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
        ? tr("Phiên xem dữ liệu không hợp lệ.", "Your viewing session is invalid.")
        : tr("Không tải được dữ liệu theo dõi. Hãy thử lại.", "Could not load monitoring data. Please try again.");
      setResult({ key, error: message });
    });
    return () => controller.abort();
  }, [application_id, from, key, model_id, to, token, valid]);

  return result?.key === key ? result : undefined;
}

type OverviewFilters = Record<keyof MetricsFilters, string>;

export default function OverviewPage() {
  const search = useSearchParams();
  const initial = {
    application_id: search.get("application_id") ?? "",
    model_id: search.get("model_id") ?? "",
    ...overviewDates(parseUtcDay(search.get("from")), parseUtcDay(search.get("to"))),
  };
  return <Overview key={search.toString()} initial={initial} />;
}

function Overview({ initial }: { initial: OverviewFilters }) {
  const user = useSessionUser();
  const token = getToken();
  const [filters, setFilters] = useState(initial);
  const [retry, setRetry] = useState(0);
  const apps = useReadableApps();
  const { from, to } = overviewDates(filters.from, filters.to);
  const query = { application_id: filters.application_id || undefined, model_id: filters.model_id.trim() || undefined,
    from: from || undefined, to: to || undefined };
  const validWindow = !from || !to || from < to;
  const result = useOverview(token, query, validWindow, retry);
  const data = result && "data" in result ? result.data : null;

  return (
    <div className={styles.content}>
      <header className={styles.header}>
        <div>
          <h1>Overview</h1>
          <p>{tr("Hoạt động AI Gateway theo ứng dụng và model", "AI Gateway activity by application and model")}</p>
        </div>
      </header>

      {user && token && <GettingStarted key={user.id} userId={user.id} token={token} />}

      <section className={styles.filters} aria-label={tr("Bộ lọc Overview", "Overview filters")}>
        <FilterFields
          values={filters}
          apps={apps}
          onChange={(field, value) => setFilters((current) => ({ ...current, [field]: value }))}
        />
      </section>

      {!validWindow && <p className={styles.notice} role="alert">{tr("Chọn ngày bắt đầu trước ngày kết thúc.", "Choose a start date before the end date.")}</p>}
      {validWindow && !result && <p className={styles.notice} role="status">{tr("Đang tải dữ liệu theo dõi…", "Loading monitoring data…")}</p>}
      {validWindow && result && "error" in result && (
        <div className={styles.notice} role="alert">
          {result.error} <button className={styles.textButton} onClick={() => setRetry(retry + 1)}>{tr("Tải lại", "Reload")}</button>
        </div>
      )}
      {validWindow && token && data && (
        <>
          <MetricsStrip summary={data.summary} filters={query} />
          {data.summary.cost_comparison && (
            <CostComparisonPanel key={JSON.stringify(query)} token={token} filters={query}
              initial={data.summary.cost_comparison} />
          )}
          <MetricsCharts summary={data.summary} from={from} to={to} />
          <div className={styles.duo}>
            <RecentRequests rows={data.recent} historyHref={requestHistoryHref(query)}
              requestHref={(id) => requestTraceHref(id, query)} />
            <CacheMetricsPanel summary={data.summary} />
          </div>
          <AlertsPanel token={token} isAdmin={user?.role === "platform_admin"} filters={query} apps={apps}
            missingCosts={data.summary.coverage.cost_requests.total - data.summary.coverage.cost_requests.available} />
          <TraceDiagnosticsPanel token={token} applicationId={query.application_id} until={to} />
          <ModelBreakdown models={data.models} />
          <ScopeMeasurements summary={data.summary} />
        </>
      )}
    </div>
  );
}
