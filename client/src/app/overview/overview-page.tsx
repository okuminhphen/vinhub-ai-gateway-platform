"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  getAlerts,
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
import { useDisplayNames } from "@/components/DisplayNames";
import { Icon } from "@/components/icons";
import { ErrorNote, PageHeader, SlideOverDrawer, StatusBadge, btnGhost } from "@/components/ui";
import { getToken } from "@/lib/f02Api";
import { useReadableApps } from "../_observability/use-readable-apps";
import { CacheMetricsPanel, MetricsStrip, ModelBreakdown, RecentRequests, ScopeMeasurements } from "./panels";
import { CostComparisonPanel } from "./cost-comparison";
import { DailyActivityChart, ProviderBreakdownCard, RoutingDistributionCard } from "./metrics-charts";
import { overviewDates, parseUtcDay } from "./utc-days";
import { AlertsPanel } from "./alerts-panel";
import { GettingStarted } from "./getting-started";
import { tr } from "@/lib/i18n";

type OverviewData = { summary: MetricsSummary; models: ModelMetrics[]; recent: RequestHistoryItem[] };
type OverviewResult = { key: string } & (
  | { data: OverviewData }
  | { error: string }
);

const DAY_MS = 86_400_000;
const isoDay = (ms: number) => new Date(ms).toISOString().slice(0, 10);

function presetRange(days: 1 | 7 | 30) {
  const today = Date.parse(isoDay(Date.now()));
  return { from: isoDay(today - (days - 1) * DAY_MS), to: isoDay(today + DAY_MS) };
}

function activePresetDays(from: string, to: string): 1 | 7 | 30 | null {
  for (const days of [1, 7, 30] as const) {
    const r = presetRange(days);
    if (r.from === from && r.to === to) return days;
  }
  return null;
}

function useOverview(token: string | null, filters: MetricsFilters, valid: boolean, retry: number) {
  const { application_id, model_id, from, to } = filters;
  const key = JSON.stringify([token, application_id, model_id, from, to, retry]);
  const [result, setResult] = useState<OverviewResult>();

  useEffect(() => {
    if (!token || !valid) return;

    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    const nextFilters = { application_id, model_id, from, to };
    Promise.all([
      getMetricsSummary(token, nextFilters, signal),
      getMetricsByModel(token, nextFilters, signal),
      getRequestHistory(token, { ...nextFilters, limit: 5 }, signal),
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

const selectCls = "h-[34px] rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)] shadow-[var(--shadow-xs)]";

function Overview({ initial }: { initial: OverviewFilters }) {
  const user = useSessionUser();
  const names = useDisplayNames();
  const token = getToken();
  const [filters, setFilters] = useState(initial);
  const [retry, setRetry] = useState(0);
  const [customDatesOpen, setCustomDatesOpen] = useState(() => activePresetDays(initial.from, initial.to) === null);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [alertCount, setAlertCount] = useState<number | null>(null);
  const apps = useReadableApps();
  const { from, to } = overviewDates(filters.from, filters.to);
  const query = {
    application_id: filters.application_id || undefined,
    model_id: filters.model_id.trim() || undefined,
    from: from || undefined,
    to: to || undefined,
  };
  const validWindow = !from || !to || from < to;
  const result = useOverview(token, query, validWindow, retry);
  const data = result && "data" in result ? result.data : null;
  const preset = activePresetDays(from, to);

  useEffect(() => {
    if (!token || !validWindow) return;
    const controller = new AbortController();
    getAlerts(token, { application_id: query.application_id, from: query.from, to: query.to }, controller.signal)
      .then((items) => { if (!controller.signal.aborted) setAlertCount(items.length); })
      .catch(() => { if (!controller.signal.aborted) setAlertCount(null); });
    return () => controller.abort();
  }, [query.application_id, query.from, query.to, token, validWindow]);

  const missingModel = filters.model_id && !names.modelIds.includes(filters.model_id);

  return (
    <div className="space-y-4">
      <PageHeader
        title="Overview"
        subtitle={tr("Giám sát lưu lượng AI Gateway, định tuyến, chi phí và sức khỏe provider", "Monitor AI Gateway traffic, routing, cost and provider health")}
      >
        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label={tr("Ứng dụng", "Application")}
            className={selectCls}
            value={filters.application_id}
            onChange={(e) => setFilters((c) => ({ ...c, application_id: e.target.value }))}
          >
            <option value="">{tr("Tất cả ứng dụng", "All permitted apps")}</option>
            {apps.map((id) => <option key={id} value={id}>{names.app(id)}</option>)}
          </select>

          <select
            aria-label="Model"
            className={selectCls}
            value={filters.model_id}
            onChange={(e) => setFilters((c) => ({ ...c, model_id: e.target.value }))}
          >
            <option value="">{tr("Mọi model", "All models")}</option>
            {missingModel && <option value={filters.model_id}>{filters.model_id}</option>}
            {names.modelIds.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
          </select>

          <div role="group" aria-label={tr("Khoảng thời gian", "Time range")} className="inline-flex h-[34px] items-center rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-0.5 text-xs shadow-[var(--shadow-xs)]">
            {([1, 7, 30] as const).map((days) => {
              const active = !customDatesOpen && preset === days;
              const label = days === 1 ? "24h" : days === 7 ? tr("7 ngày", "7d") : tr("30 ngày", "30d");
              return (
                <button
                  key={days}
                  type="button"
                  onClick={() => {
                    setCustomDatesOpen(false);
                    setFilters((c) => ({ ...c, ...presetRange(days) }));
                  }}
                  className={`cursor-pointer rounded-md px-2.5 py-1 font-medium transition ${active ? "bg-[var(--surface)] font-semibold text-[var(--ink)] shadow-[var(--shadow-xs)]" : "text-[var(--muted)] hover:text-[var(--ink)]"}`}
                >
                  {label}
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => setCustomDatesOpen((v) => !v)}
              className={`cursor-pointer rounded-md px-2.5 py-1 font-medium transition ${customDatesOpen ? "bg-[var(--surface)] font-semibold text-[var(--ink)] shadow-[var(--shadow-xs)]" : "text-[var(--muted)] hover:text-[var(--ink)]"}`}
            >
              {tr("Tùy chọn", "Custom")}
            </button>
          </div>

          <button type="button" className={`${btnGhost} text-xs`} onClick={() => setAlertsOpen(true)}>
            <Icon name="bell" className="h-3.5 w-3.5" />
            <span>{tr("Cảnh báo", "Alerts")}</span>
            {alertCount !== null && alertCount > 0 && <StatusBadge tone="amber">{alertCount}</StatusBadge>}
          </button>
        </div>
      </PageHeader>

      {customDatesOpen && (
        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] px-4 py-2.5 text-xs shadow-[var(--shadow-xs)]">
          <label className="flex items-center gap-2 text-[var(--muted)]">
            <span>{tr("Từ ngày (UTC)", "From (UTC)")}</span>
            <input
              type="date"
              className={selectCls}
              value={filters.from}
              onChange={(e) => setFilters((c) => ({ ...c, from: e.target.value }))}
            />
          </label>
          <label className="flex items-center gap-2 text-[var(--muted)]">
            <span>{tr("Đến trước (UTC)", "Before (UTC)")}</span>
            <input
              type="date"
              className={selectCls}
              value={filters.to}
              onChange={(e) => setFilters((c) => ({ ...c, to: e.target.value }))}
            />
          </label>
        </div>
      )}

      {user && token && <GettingStarted key={user.id} userId={user.id} token={token} />}

      {!validWindow && <ErrorNote message={tr("Chọn ngày bắt đầu trước ngày kết thúc.", "Choose a start date before the end date.")} />}
      {validWindow && !result && (
        <p role="status" className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 text-sm text-[var(--muted)]">
          {tr("Đang tải dữ liệu theo dõi…", "Loading monitoring data…")}
        </p>
      )}
      {validWindow && result && "error" in result && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-[var(--error)]/40 bg-[var(--error-bg)] p-4 text-sm text-[var(--error)]">
          <span>{result.error}</span>
          <button type="button" className={btnGhost} onClick={() => setRetry(retry + 1)}>{tr("Tải lại", "Reload")}</button>
        </div>
      )}

      {validWindow && token && data && (
        <>
          <MetricsStrip summary={data.summary} filters={query} />

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <div className="xl:col-span-7">
              <DailyActivityChart summary={data.summary} from={from} to={to} />
            </div>
            <div className="flex flex-col gap-4 xl:col-span-5">
              {data.summary.cost_comparison && (
                <CostComparisonPanel
                  key={JSON.stringify(query)}
                  token={token}
                  filters={query}
                  initial={data.summary.cost_comparison}
                />
              )}
              <div className="grid flex-1 grid-cols-1 gap-4 sm:grid-cols-2">
                <CacheMetricsPanel summary={data.summary} />
                <ProviderBreakdownCard rows={data.summary.provider_breakdown} />
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <div className="xl:col-span-6">
              <ModelBreakdown models={data.models} />
            </div>
            <div className="xl:col-span-6">
              <RecentRequests
                rows={data.recent}
                historyHref={requestHistoryHref(query)}
                requestHref={(id) => requestTraceHref(id, query)}
              />
            </div>
          </div>

          {data.summary.routing_distribution && (
            <RoutingDistributionCard rows={data.summary.routing_distribution} />
          )}

          <ScopeMeasurements summary={data.summary} />
        </>
      )}

      {alertsOpen && token && (
        <SlideOverDrawer
          title={tr("Cảnh báo vượt ngưỡng & Kênh gửi", "Threshold Alerts & Delivery")}
          subtitle={tr("Theo dõi ngân sách chi phí, độ trễ P95 và cấu hình ngưỡng cảnh báo", "Monitor cost/latency thresholds and configure alert rules")}
          size="lg"
          onClose={() => setAlertsOpen(false)}
        >
          <AlertsPanel
            token={token}
            isAdmin={user?.role === "platform_admin"}
            filters={query}
            apps={apps}
            missingCosts={data ? data.summary.coverage.cost_requests.total - data.summary.coverage.cost_requests.available : 0}
          />
        </SlideOverDrawer>
      )}
    </div>
  );
}
