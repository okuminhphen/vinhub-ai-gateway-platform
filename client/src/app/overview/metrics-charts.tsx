import { useState } from "react";
import type { ReactNode } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import type { DailyMetrics, MetricsSummary, ProviderMetrics, RoutingDistributionEntry } from "@/lib/observability";
import { formatCost, formatLatency, formatRate, integer } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import { chartDates } from "./utc-days";
import { DailyLineChart } from "./daily-line-chart";
import { tr } from "@/lib/i18n";

type ChartRow = { id: string; label: string; amount: number | null; display: string; coverage?: string };

function Bars({ rows, label, scale }: { rows: ChartRow[]; label: string; scale?: number }) {
  // Nhiều nhóm chung một thang thì cột nhãn và số phải rộng bằng nhau để độ dài thanh so được.
  const rowClass = scale === undefined ? styles.barRow : `${styles.barRow} ${styles.sharedScaleRow}`;
  if (!rows.length) return <p className={styles.empty}>{tr("Không có request trong khoảng đã chọn.", "No requests in the selected range.")}</p>;
  const maximum = scale ?? rows.reduce((max, { amount }) => Math.max(max, amount ?? 0), 0);
  return (
    <ul className={styles.bars} aria-label={label}>
      {rows.map(({ id, label, amount, display, coverage }) => (
        <li key={id} className={rowClass}>
          <span className={styles.barLabel}>{label}</span>
          <span className={styles.track} aria-hidden="true">
            {amount !== null && maximum > 0 && <span style={{ width: `${amount / maximum * 100}%` }} />}
          </span>
          <span className={styles.barValue}>
            <strong>{display}</strong>
            {coverage && <small>{coverage}</small>}
          </span>
        </li>
      ))}
    </ul>
  );
}

const metrics = [
  { key: "total_requests", label: "Request", format: (value: number) => integer.format(value), min: 4 },
  { key: "total_cost_usd", get label() { return tr("Chi phí ước tính", "Estimated cost"); }, format: (value: number) => formatCost(String(value)), min: 0.000001 },
  { key: "total_tokens", label: "Token", format: (value: number) => integer.format(value), min: 4 },
  { key: "error_rate", get label() { return tr("Tỷ lệ lỗi", "Error rate"); }, format: formatRate, min: 1 },
  { key: "p95_latency_ms", label: "P95 latency", format: formatLatency, min: 4 },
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

function ProviderBreakdown({ rows }: { rows: ProviderMetrics[] }) {
  return (
    <section className={styles.panel} aria-labelledby="overview-providers">
      <div className={styles.panelHeading}>
        <h2 id="overview-providers">{tr("Lượt gọi theo provider", "Calls by provider")}</h2><span>{tr("Gồm cả lỗi và fallback", "Includes errors and fallbacks")}</span>
      </div>
      <Bars label={tr("Số lượt gọi theo provider", "Number of calls by provider")} rows={rows.map((row) => ({
        id: row.provider_id === null ? "unknown" : "provider:" + row.provider_id,
        label: row.provider_name ?? tr("Chưa xác định", "Unknown"),
        amount: row.total_attempts,
        display: integer.format(row.total_attempts),
      }))} />
    </section>
  );
}

const difficulties = [
  { id: "easy", get label() { return tr("Dễ", "Easy"); } }, { id: "medium", get label() { return tr("Trung bình", "Medium"); } }, { id: "hard", get label() { return tr("Khó", "Hard"); } },
  { id: null, get label() { return tr("Chưa phân loại", "Unclassified"); } },
] as const;

function RoutingDistribution({ rows }: { rows: RoutingDistributionEntry[] }) {
  const names = useDisplayNames();
  // Cùng một thang cho mọi nhóm để độ dài thanh so được giữa các độ khó.
  const scale = rows.reduce((max, row) => Math.max(max, row.request_count), 0);
  return (
    <section className={styles.panel} aria-labelledby="overview-routing">
      <div className={styles.panelHeading}>
        <h2 id="overview-routing">{tr("Phân bố độ khó → model", "Difficulty → model distribution")}</h2><span>{tr("Số request theo model trả kết quả", "Requests by responding model")}</span>
      </div>
      {!rows.length && <p className={styles.empty}>{tr("Không có request trong khoảng đã chọn.", "No requests in the selected range.")}</p>}
      {difficulties.map(({ id, label }) => {
        const group = rows.filter((row) => row.difficulty === id);
        if (!group.length) return null;
        const total = group.reduce((sum, row) => sum + row.request_count, 0);
        return (
          <div key={id ?? "none"}>
            <h3 className={styles.barGroup}>{label} · {integer.format(total)} {tr("request", "requests")}</h3>
            <Bars scale={scale} label={tr(`Model trả kết quả cho request độ khó ${label}`, `Responding models for ${label} requests`)} rows={group.map((row) => ({
              id: row.model_id === null ? "none" : "model:" + row.model_id,
              label: row.model_id ? names.model(row.model_id) : tr("Chưa có kết quả", "No results yet"),
              amount: row.request_count,
              display: integer.format(row.request_count),
            }))} />
          </div>
        );
      })}
    </section>
  );
}

export function MetricsCharts({ summary, from, to, children }: { summary: MetricsSummary; from: string; to: string; children?: ReactNode }) {
  const names = useDisplayNames();
  const [metric, setMetric] = useState<(typeof metrics)[number]>(metrics[0]);
  const observed = summary.daily_metrics.map((day) => day.date);
  const dates = chartDates(from, to, observed);
  const byDate = new Map(summary.daily_metrics.map((day) => [day.date, day]));
  return (
    <div className={styles.charts}>
      <section className={styles.panel} aria-labelledby="overview-period">
        <div className={styles.panelHeading}>
          <div>
            <h2 id="overview-period">{tr("Hoạt động theo ngày", "Daily activity")}</h2>
            <span>{dates === observed ? tr("UTC · Ngày có request", "UTC · Days with requests") : "UTC"}</span>
          </div>
          <div className={styles.chartField}>
            <label htmlFor="trend-metric">{tr("Chỉ số", "Metric")}</label>
            <select id="trend-metric" value={metric.key} onChange={(event) => {
              const selected = metrics.find(({ key }) => key === event.target.value);
              if (selected) setMetric(selected);
            }}>
              {metrics.map(({ key, label }) => <option key={key} value={key}>{label}</option>)}
            </select>
          </div>
        </div>
        <DailyLineChart
          label={metric.label}
          formatAxis={metric.format}
          unitMinimum={metric.min}
          rows={dates.map((date) => ({ date, ...dailyValue(metric.key, byDate.get(date)) }))}
        />
      </section>
      <div className={styles.chartBreakdowns}>
        {summary.routing_distribution && <RoutingDistribution rows={summary.routing_distribution} />}
        <ProviderBreakdown rows={summary.provider_breakdown} />
        <section className={styles.panel} aria-labelledby="overview-models">
          <div className={styles.panelHeading}><h2 id="overview-models">{tr("Model trả kết quả", "Responding model")}</h2></div>
          <Bars label={tr("Số request theo model trả kết quả", "Requests by responding model")} rows={summary.model_distribution.map((row) => ({
            id: row.model_id === null ? "none" : "model:" + row.model_id,
            label: row.model_id ? names.model(row.model_id) : tr("Chưa có kết quả", "No results yet"),
            amount: row.request_count,
            display: integer.format(row.request_count),
          }))} />
        </section>
        {children}
      </div>
    </div>
  );
}
