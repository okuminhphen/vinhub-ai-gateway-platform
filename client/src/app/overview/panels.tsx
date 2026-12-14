import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { EmptyState, Sparkline, StatusBadge } from "@/components/ui";
import { requestHistoryHref, type MetricsFilters, type MetricsSummary, type ModelMetrics, type RequestHistoryItem } from "@/lib/observability";
import { decimals, formatCost, formatLatency, formatRate, integer } from "../_observability/format";
import { RequestTable } from "../_observability/request-table";
import { tr } from "@/lib/i18n";

function classifierLine({ classifier_cost_usd, classifier_cost_coverage: coverage }: MetricsSummary) {
  if (classifier_cost_usd === undefined) return undefined;
  const partial = coverage && coverage.available < coverage.total
    ? tr(` · ${coverage.available}/${coverage.total} có phí`, ` · ${coverage.available}/${coverage.total} priced`) : "";
  return tr(`Bộ phân loại: ${formatCost(classifier_cost_usd)}${partial}`, `Classifier: ${formatCost(classifier_cost_usd)}${partial}`);
}

export function MetricsStrip({ summary, filters }: { summary: MetricsSummary; filters: MetricsFilters }) {
  const { coverage, daily_metrics } = summary;
  const requestSeries = daily_metrics.map((d) => d.total_requests);
  const costSeries = daily_metrics.map((d) => Number(d.total_cost_usd ?? 0));
  const latencySeries = daily_metrics.map((d) => d.p95_latency_ms ?? 0);

  return (
    <dl
      aria-label={tr("Chỉ số tổng quan", "Summary metrics")}
      className="grid grid-cols-1 divide-y divide-[var(--line)] overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)] sm:grid-cols-2 lg:grid-cols-5 lg:divide-x lg:divide-y-0"
    >
      {/* 1. Requests */}
      <div className="flex flex-col justify-between gap-2 p-4">
        <div>
          <dt className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--muted)]">
            <span>{tr("Yêu cầu", "Requests")}</span>
            <StatusBadge tone="green">{formatRate(summary.success_rate)}</StatusBadge>
          </dt>
          <dd className="mt-1 text-2xl font-bold tracking-tight tabular-nums">{integer.format(summary.total_requests)}</dd>
          <dd className="mt-0.5 text-[11px] text-[var(--muted)]">
            {tr(`${formatRate(summary.success_rate)} thành công`, `${formatRate(summary.success_rate)} successful`)}
          </dd>
        </div>
        <Sparkline values={requestSeries} color="var(--brand)" className="h-9 w-full" />
      </div>

      {/* 2. Estimated Spend */}
      <div className="flex flex-col justify-between gap-2 p-4">
        <div>
          <dt className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--muted)]">
            <span>{tr("Chi phí ước tính", "Estimated cost")}</span>
          </dt>
          <dd className="mt-1 text-2xl font-bold tracking-tight tabular-nums">{formatCost(summary.total_cost_usd)}</dd>
          <dd className="mt-0.5 text-[11px] text-[var(--muted)]">
            {tr(`${coverage.cost_attempts.available}/${coverage.cost_attempts.total} lượt có phí`, `${coverage.cost_attempts.available}/${coverage.cost_attempts.total} calls priced`)}
            <span className="block">{tr("Tổng số lượt gồm các lần gọi model, kể cả dự phòng, và các lượt phụ trợ. Một yêu cầu có thể có nhiều lượt.", "Counts model calls, including fallbacks, and auxiliary calls. One request can include multiple calls.")}</span>
          </dd>
          {classifierLine(summary) && <dd className="text-[11px] text-[var(--muted)]">{classifierLine(summary)}</dd>}
        </div>
        <Sparkline values={costSeries} color="var(--hue-2)" className="h-9 w-full" />
      </div>

      {/* 3. P95 Latency */}
      <div className="flex flex-col justify-between gap-2 p-4">
        <div>
          <dt className="flex items-center justify-between gap-2 text-xs font-medium text-[var(--muted)]">
            <span>{tr("Độ trễ P95", "P95 latency")}</span>
            <StatusBadge tone="gray">P50: {formatLatency(summary.p50_latency_ms)}</StatusBadge>
          </dt>
          <dd className="mt-1 text-2xl font-bold tracking-tight tabular-nums">{formatLatency(summary.p95_latency_ms)}</dd>
          <dd className="mt-0.5 text-[11px] text-[var(--muted)]">
            {tr(`${coverage.latency.available}/${coverage.latency.total} request có số đo`, `${coverage.latency.available}/${coverage.latency.total} requests measured`)}
          </dd>
        </div>
        <Sparkline values={latencySeries} color="var(--success)" className="h-9 w-full" />
      </div>

      {/* 4. Error Rate */}
      <div className="flex flex-col justify-between gap-2 p-4">
        <div>
          <dt className="text-xs font-medium text-[var(--muted)]">{tr("Tỷ lệ lỗi", "Error rate")}</dt>
          <dd className={`mt-1 text-2xl font-bold tracking-tight tabular-nums ${summary.error_count > 0 ? "text-[var(--error)]" : ""}`}>
            {formatRate(summary.error_rate)}
          </dd>
          <dd className="mt-0.5 text-[11px] text-[var(--muted)]">
            {tr(`${summary.error_count} request lỗi`, `${summary.error_count} failed requests`)}
          </dd>
        </div>
        <dd className="pt-1">
          <Link href={requestHistoryHref({ ...filters, status: "error" })} className="text-xs font-medium text-[var(--brand)] underline underline-offset-4">
            {tr("Xem request lỗi →", "View failed requests →")}
          </Link>
        </dd>
      </div>

      {/* 5. Fallback */}
      <div className="flex flex-col justify-between gap-2 p-4">
        <div>
          <dt className="text-xs font-medium text-[var(--muted)]">{tr("Dự phòng", "Fallback")}</dt>
          <dd className={`mt-1 text-2xl font-bold tracking-tight tabular-nums ${summary.fallback_count > 0 ? "text-[var(--warning)]" : ""}`}>
            {formatRate(summary.fallback_rate)}
          </dd>
          <dd className="mt-0.5 text-[11px] text-[var(--muted)]">
            {tr(`${summary.fallback_count} yêu cầu dùng dự phòng`, `${summary.fallback_count} fallback requests`)}
          </dd>
        </div>
        <dd className="pt-1">
          <Link href={requestHistoryHref({ ...filters, fallback_used: true })} className="text-xs font-medium text-[var(--brand)] underline underline-offset-4">
            {tr("Xem request fallback →", "View fallback requests →")}
          </Link>
        </dd>
      </div>
    </dl>
  );
}

export function CacheMetricsPanel({ summary }: { summary: MetricsSummary }) {
  const cache = summary.cache;
  const fields = [
    { key: tr("Trúng", "Hit"), value: cache?.hits, color: "var(--brand)", hint: tr("Từ cache", "Cached") },
    { key: tr("Trượt", "Miss"), value: cache?.misses, color: "var(--hue-2)", hint: tr("Gọi model", "Model call") },
    { key: tr("Bỏ qua", "Bypass"), value: cache?.bypasses, color: "var(--muted)", hint: tr("Không cache", "Bypassed") },
  ] as const;
  const total = fields.reduce((sum, item) => sum + (item.value ?? 0), 0);

  return (
    <section
      aria-labelledby="overview-cache"
      className="flex flex-col justify-between gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 id="overview-cache" className="text-sm font-semibold">{tr("Bộ nhớ đệm Gateway", "Cache Gateway")}</h2>
        <StatusBadge tone="brand">
          {cache ? `${tr("Tỷ lệ trúng", "Hit")} ${formatRate(cache.hit_rate)}` : "N/A"}
        </StatusBadge>
      </div>

      <div className="flex h-2 overflow-hidden rounded-full bg-[var(--surface-subtle)]" aria-hidden="true">
        {total > 0 && fields.map((f) =>
          f.value ? <span key={f.key} style={{ flexGrow: f.value, backgroundColor: f.color }} /> : null,
        )}
      </div>

      <dl className="grid grid-cols-3 gap-2 text-xs">
        {fields.map((f) => (
          <div key={f.key} title={f.hint}>
            <dt className="flex items-center gap-1.5 text-[11px] text-[var(--muted)]">
              <span className="inline-block size-2 rounded-xs" style={{ backgroundColor: f.color }} aria-hidden="true" />
              {f.key}
            </dt>
            <dd className="mt-0.5 text-sm font-semibold tabular-nums">
              {f.value === undefined ? "N/A" : integer.format(f.value)}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function ScopeMeasurements({ summary }: { summary: MetricsSummary }) {
  const tokens = (value: number | null) => (value === null ? "N/A" : integer.format(value));
  const fields = [
    [tr("Token đầu vào", "Token input"), tokens(summary.prompt_tokens)],
    [tr("Token đầu ra", "Token output"), tokens(summary.completion_tokens)],
    [tr("Tổng token", "Total tokens"), tokens(summary.total_tokens)],
    [tr("Chi phí trung bình / request", "Average cost / request"), formatCost(summary.average_cost_usd)],
    [tr("Latency trung bình", "Average latency"), formatLatency(summary.average_latency_ms)],
    [tr("Độ trễ P50", "P50 latency"), formatLatency(summary.p50_latency_ms)],
  ];
  return (
    <details className="rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)]">
      <summary className="cursor-pointer px-4 py-3 text-sm font-semibold">{tr("Số đo bổ sung", "Additional metrics")}</summary>
      <dl className="grid grid-cols-2 gap-3 border-t border-[var(--line)] px-4 py-3 text-xs sm:grid-cols-3 lg:grid-cols-6">
        {fields.map(([name, value]) => (
          <div key={name}>
            <dt className="text-[var(--muted)]">{name}</dt>
            <dd className="mt-0.5 text-sm font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export function RecentRequests({
  rows, historyHref, requestHref,
}: {
  rows: RequestHistoryItem[];
  historyHref: string;
  requestHref: (id: string) => string;
}) {
  return (
    <section
      aria-labelledby="overview-recent"
      className="flex flex-col overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)]"
    >
      <div className="flex items-center justify-between gap-2 border-b border-[var(--line)] px-4 py-3">
        <h2 id="overview-recent" className="text-sm font-semibold">{tr("Request gần đây", "Recent requests")}</h2>
        <Link href={historyHref} className="text-xs font-medium text-[var(--brand)] underline-offset-4 hover:underline">
          {tr("Xem tất cả trace →", "View all traces →")}
        </Link>
      </div>
      <RequestTable rows={rows} label={tr("Bảng request gần đây", "Recent requests table")} compact requestHref={requestHref} />
    </section>
  );
}

const qualitySourceLabels = {
  get fixture() { return tr("Benchmark F05 (dữ liệu thử)", "F05 benchmark (test data)"); },
  live: "Benchmark F05",
  get imported_benchmark() { return tr("Benchmark F05 (nhập)", "F05 benchmark (imported)"); },
};

export function ModelBreakdown({ models }: { models: ModelMetrics[] }) {
  return (
    <section
      aria-labelledby="overview-breakdown"
      className="flex flex-col overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)]"
    >
      <div className="flex items-center justify-between gap-2 border-b border-[var(--line)] px-4 py-3">
        <h2 id="overview-breakdown" className="text-sm font-semibold">{tr("Hiệu năng & Chi phí theo model", "Breakdown by model")}</h2>
        <span className="text-xs text-[var(--muted)]">{models.length} models</span>
      </div>
      {models.length ? (
        <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={tr("Bảng số đo theo model", "Metrics by model table")}>
          <table className="min-w-full whitespace-nowrap text-left text-[13px] tabular-nums">
            <thead>
              <tr className="border-b border-[var(--line)] bg-[var(--surface-subtle)] text-[11px] uppercase tracking-wider text-[var(--muted)]">
                <th scope="col" className="px-4 py-2.5 font-semibold">Model</th>
                <th scope="col" className="px-3 py-2.5 font-semibold">{tr("Lượt gọi", "Calls")}</th>
                <th scope="col" className="px-3 py-2.5 font-semibold">Token</th>
                <th scope="col" className="px-3 py-2.5 font-semibold">{tr("Chi phí", "Cost")}</th>
                <th scope="col" className="px-3 py-2.5 font-semibold">P50 / P95</th>
                <th scope="col" className="px-4 py-2.5 font-semibold">{tr("Chất lượng", "Quality")}</th>
              </tr>
            </thead>
            <tbody>
              {models.map((model) => (
                <tr key={model.model_id} className="border-b border-[var(--line)] last:border-0">
                  <th scope="row" className="px-4 py-2.5 font-semibold">
                    <ModelName id={model.model_id} />
                  </th>
                  <td className="px-3 py-2.5">{integer.format(model.total_attempts)}</td>
                  <td className="px-3 py-2.5">{model.total_tokens === null ? "N/A" : integer.format(model.total_tokens)}</td>
                  <td className="px-3 py-2.5">{formatCost(model.total_cost_usd)}</td>
                  <td className="px-3 py-2.5 text-xs text-[var(--muted)]">
                    {formatLatency(model.p50_latency_ms)} / <span className="text-[var(--ink)] font-medium">{formatLatency(model.p95_latency_ms)}</span>
                  </td>
                  <td className="px-4 py-2.5">
                    {model.quality?.length ? (
                      model.quality.map((item) => (
                        <div key={`${item.application_id}/${item.source}`} className="flex flex-col">
                          <span className="font-semibold text-[var(--success)]">{decimals.format(item.score)}</span>
                          <small className="text-[11px] text-[var(--muted)]" title={item.source}>
                            {item.source_type ? qualitySourceLabels[item.source_type] : item.source} · <ApplicationName id={item.application_id} />
                          </small>
                        </div>
                      ))
                    ) : (
                      <span className="text-xs text-[var(--muted)]">N/A</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <EmptyState href="/playground" action={tr("Gửi thử trong Playground", "Try one in the Playground")}>
          {tr("Chưa có lượt gọi model.", "No model calls yet.")}
        </EmptyState>
      )}
    </section>
  );
}
