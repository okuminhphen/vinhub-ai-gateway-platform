import { useState } from "react";
import type { ReactNode } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import type { DailyMetrics, MetricsSummary, ProviderMetrics, RoutingDistributionEntry } from "@/lib/observability";
import { formatCost, formatLatency, formatRate, integer } from "../_observability/format";
import { chartDates } from "./utc-days";
import { DailyLineChart } from "./daily-line-chart";
import { tr } from "@/lib/i18n";

type ChartRow = { id: string; label: string; amount: number | null; display: string; coverage?: string };

function Bars({ rows, label, scale }: { rows: ChartRow[]; label: string; scale?: number }) {
  if (!rows.length) {
    return <p className="py-4 text-xs text-[var(--muted)]">{tr("Không có request trong khoảng đã chọn.", "No requests in the selected range.")}</p>;
  }
  const maximum = scale ?? rows.reduce((max, { amount }) => Math.max(max, amount ?? 0), 0);
  return (
    <ul className="space-y-2.5 text-xs" aria-label={label}>
      {rows.map(({ id, label: rowLabel, amount, display, coverage }) => (
        <li key={id} className="space-y-1">
          <div className="flex items-baseline justify-between gap-2">
            <span className="truncate font-medium text-[var(--ink)]">{rowLabel}</span>
            <span className="shrink-0 tabular-nums font-semibold">
              {display}
              {coverage && <small className="ml-1 font-normal text-[var(--muted)]">({coverage})</small>}
            </span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-[var(--surface-subtle)]" aria-hidden="true">
            {amount !== null && maximum > 0 && (
              <div className="h-full rounded-full bg-[var(--brand)]" style={{ width: `${(amount / maximum) * 100}%` }} />
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

const metrics = [
  { key: "total_requests", label: "Requests", format: (value: number) => integer.format(value), min: 4 },
  { key: "total_cost_usd", get label() { return tr("Chi phí", "Spend"); }, format: (value: number) => formatCost(String(value)), min: 0.000001 },
  { key: "total_tokens", label: "Tokens", format: (value: number) => integer.format(value), min: 4 },
  { key: "error_rate", get label() { return tr("Tỷ lệ lỗi", "Errors"); }, format: formatRate, min: 1 },
  { key: "p95_latency_ms", label: "P95", format: formatLatency, min: 4 },
] as const;

type Metric = (typeof metrics)[number]["key"];

function dailyValue(metric: Metric, day?: DailyMetrics): Omit<ChartRow, "id" | "label"> {
  const coverage = day?.coverage;
  const measured = (amount: number | null, display: string, samples?: { available: number; total: number }) => ({
    amount,
    display,
    coverage: samples && samples.available < samples.total ? tr(`${samples.available}/${samples.total} có số đo`, `${samples.available}/${samples.total} measured`) : undefined,
  });

  switch (metric) {
    case "total_requests": {
      const count = day?.total_requests ?? 0;
      return measured(count, integer.format(count));
    }
    case "total_cost_usd": {
      const cost = day?.total_cost_usd ?? null;
      return measured(cost === null ? null : Number(cost), formatCost(cost), coverage?.cost_attempts);
    }
    case "total_tokens": {
      const tokens = day?.total_tokens ?? null;
      return measured(tokens, tokens === null ? "N/A" : integer.format(tokens), coverage?.tokens);
    }
    case "error_rate": {
      const rate = day?.error_rate ?? null;
      return measured(rate, formatRate(rate));
    }
    case "p95_latency_ms": {
      const latency = day?.p95_latency_ms ?? null;
      return measured(latency, formatLatency(latency), coverage?.latency);
    }
  }
}

export function ProviderBreakdownCard({ rows }: { rows: ProviderMetrics[] }) {
  return (
    <section
      aria-labelledby="overview-providers"
      className="flex flex-col justify-between gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="flex items-center justify-between gap-2">
        <h2 id="overview-providers" className="text-sm font-semibold">{tr("Lượt gọi theo provider", "Calls by provider")}</h2>
        <span className="text-[11px] text-[var(--muted)]">{tr("Gồm lỗi & fallback", "Incl. errors & fallback")}</span>
      </div>
      <Bars
        label={tr("Số lượt gọi theo provider", "Number of calls by provider")}
        rows={rows.map((row) => ({
          id: row.provider_id === null ? "unknown" : "provider:" + row.provider_id,
          label: row.provider_name ?? tr("Chưa xác định", "Unknown"),
          amount: row.total_attempts,
          display: integer.format(row.total_attempts),
        }))}
      />
    </section>
  );
}

const difficulties = [
  { id: "easy", get label() { return tr("Dễ", "Easy"); } },
  { id: "medium", get label() { return tr("Trung bình", "Medium"); } },
  { id: "hard", get label() { return tr("Khó", "Hard"); } },
  { id: null, get label() { return tr("Chưa phân loại", "Unclassified"); } },
] as const;

export function RoutingDistributionCard({ rows }: { rows: RoutingDistributionEntry[] }) {
  const names = useDisplayNames();
  const scale = rows.reduce((max, row) => Math.max(max, row.request_count), 0);
  return (
    <section
      aria-labelledby="overview-routing"
      className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 id="overview-routing" className="text-sm font-semibold">{tr("Phân bố độ khó → model", "Difficulty → model distribution")}</h2>
        <span className="text-xs text-[var(--muted)]">{tr("Theo model trả kết quả", "By responding model")}</span>
      </div>
      {!rows.length ? (
        <p className="py-3 text-xs text-[var(--muted)]">{tr("Không có request trong khoảng đã chọn.", "No requests in the selected range.")}</p>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {difficulties.map(({ id, label }) => {
            const group = rows.filter((row) => row.difficulty === id);
            if (!group.length) return null;
            const total = group.reduce((sum, row) => sum + row.request_count, 0);
            return (
              <div key={id ?? "none"} className="rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3">
                <h3 className="mb-2 text-xs font-semibold">
                  {label} · <span className="text-[var(--muted)]">{integer.format(total)} req</span>
                </h3>
                <Bars
                  scale={scale}
                  label={tr(`Model trả kết quả cho request độ khó ${label}`, `Responding models for ${label} requests`)}
                  rows={group.map((row) => ({
                    id: row.model_id === null ? "none" : "model:" + row.model_id,
                    label: row.model_id ? names.model(row.model_id) : tr("Chưa có kết quả", "No results yet"),
                    amount: row.request_count,
                    display: integer.format(row.request_count),
                  }))}
                />
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

export function DailyActivityChart({ summary, from, to }: { summary: MetricsSummary; from: string; to: string }) {
  const [metric, setMetric] = useState<(typeof metrics)[number]>(metrics[0]);
  const observed = summary.daily_metrics.map((day) => day.date);
  const dates = chartDates(from, to, observed);
  const byDate = new Map(summary.daily_metrics.map((day) => [day.date, day]));

  return (
    <section
      aria-labelledby="overview-period"
      className="flex flex-col justify-between rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="overview-period" className="text-sm font-semibold">{tr("Hoạt động theo ngày", "Daily activity")}</h2>
          <p className="text-xs text-[var(--muted)]">
            {dates === observed ? tr("UTC · Ngày có request", "UTC · Days with requests") : "UTC"}
          </p>
        </div>
        <div role="tablist" aria-label={tr("Chọn chỉ số biểu đồ", "Select chart metric")} className="inline-flex rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-0.5 text-xs">
          {metrics.map((m) => {
            const active = m.key === metric.key;
            return (
              <button
                key={m.key}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setMetric(m)}
                className={`cursor-pointer rounded-md px-2.5 py-1 font-medium transition ${active ? "bg-[var(--surface)] font-semibold text-[var(--ink)] shadow-[var(--shadow-xs)]" : "text-[var(--muted)] hover:text-[var(--ink)]"}`}
              >
                {m.label}
              </button>
            );
          })}
        </div>
      </div>
      <DailyLineChart
        label={metric.label}
        formatAxis={metric.format}
        unitMinimum={metric.min}
        rows={dates.map((date) => ({ date, ...dailyValue(metric.key, byDate.get(date)) }))}
      />
    </section>
  );
}

/** Giữ export cũ để tương thích nếu có nơi gọi kèm Breakdown bên dưới. */
export function MetricsCharts({ summary, from, to, children }: { summary: MetricsSummary; from: string; to: string; children?: ReactNode }) {
  const names = useDisplayNames();
  return (
    <div className="space-y-4">
      <DailyActivityChart summary={summary} from={from} to={to} />
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {summary.routing_distribution && <RoutingDistributionCard rows={summary.routing_distribution} />}
        <ProviderBreakdownCard rows={summary.provider_breakdown} />
        <section aria-labelledby="overview-models" className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]">
          <h2 id="overview-models" className="mb-3 text-sm font-semibold">{tr("Model trả kết quả", "Responding model")}</h2>
          <Bars
            label={tr("Số request theo model trả kết quả", "Requests by responding model")}
            rows={summary.model_distribution.map((row) => ({
              id: row.model_id === null ? "none" : "model:" + row.model_id,
              label: row.model_id ? names.model(row.model_id) : tr("Chưa có kết quả", "No results yet"),
              amount: row.request_count,
              display: integer.format(row.request_count),
            }))}
          />
        </section>
        {children}
      </div>
    </div>
  );
}
