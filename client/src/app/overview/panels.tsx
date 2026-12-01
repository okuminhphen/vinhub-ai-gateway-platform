import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { requestHistoryHref, type MetricsFilters, type MetricsSummary, type ModelMetrics, type RequestHistoryItem } from "@/lib/observability";
import { decimals, formatCost, formatLatency, formatRate, integer } from "../_observability/format";
import { RequestTable } from "../_observability/request-table";
import styles from "../_observability/dashboard.module.css";

function classifierLine({ classifier_cost_usd, classifier_cost_coverage: coverage }: MetricsSummary) {
  if (classifier_cost_usd === undefined) return undefined;
  const partial = coverage && coverage.available < coverage.total
    ? ` · ${coverage.available}/${coverage.total} lượt có phí` : "";
  return `trong đó classifier: ${formatCost(classifier_cost_usd)}${partial}`;
}

export function MetricsStrip({ summary, filters }: { summary: MetricsSummary; filters: MetricsFilters }) {
  const { coverage } = summary;
  const metrics = [
    { name: "Requests", value: integer.format(summary.total_requests), detail: `${formatRate(summary.success_rate)} thành công` },
    {
      name: "Chi phí ước tính",
      value: formatCost(summary.total_cost_usd),
      detail: `${coverage.cost_attempts.available}/${coverage.cost_attempts.total} lượt có chi phí`,
      extra: classifierLine(summary),
    },
    {
      name: "P95 latency",
      value: formatLatency(summary.p95_latency_ms),
      detail: `${coverage.latency.available}/${coverage.latency.total} request có số đo`,
    },
    { name: "Tỷ lệ lỗi", value: formatRate(summary.error_rate), detail: `${summary.error_count} request lỗi`,
      href: requestHistoryHref({ ...filters, status: "error" }), action: "Xem request lỗi" },
    { name: "Fallback", value: formatRate(summary.fallback_rate), detail: `${summary.fallback_count} request fallback`,
      href: requestHistoryHref({ ...filters, fallback_used: true }), action: "Xem request fallback" },
  ];

  return (
    <dl className={styles.metrics} aria-label="Chỉ số tổng quan">
      {metrics.map(({ name, value, detail, extra, href, action }) => (
        <div key={name} className={styles.metric}>
          <dt>{name}</dt>
          <dd>{value}</dd>
          <dd className={styles.metricDetail}>{detail}</dd>
          {extra && <dd className={styles.metricDetail}>{extra}</dd>}
          {href && <dd className={styles.metricDetail}><Link className={styles.requestLink} href={href}>{action}</Link></dd>}
        </div>
      ))}
    </dl>
  );
}

export function CacheMetricsPanel({ summary }: { summary: MetricsSummary }) {
  const cache = summary.cache;
  const fields = [["Hit", cache?.hits], ["Miss", cache?.misses], ["Bypass", cache?.bypasses]] as const;
  return <section className={styles.panel} aria-labelledby="overview-cache">
    <div className={styles.panelHeading}>
      <h2 id="overview-cache">Cache Gateway</h2>
      <span>{cache ? `Tỷ lệ hit ${formatRate(cache.hit_rate)}` : "Chưa có dữ liệu cache từ API"}</span>
    </div>
    <dl className={styles.secondaryMetrics}>
      {fields.map(([label, count]) => <div key={label}>
        <dt>{label}</dt><dd>{count === undefined ? "N/A" : integer.format(count)}</dd>
      </div>)}
    </dl>
  </section>;
}

export function ScopeMeasurements({ summary }: { summary: MetricsSummary }) {
  const tokens = (value: number | null) => value === null ? "N/A" : integer.format(value);
  const fields = [
    ["Token input", tokens(summary.prompt_tokens)],
    ["Token output", tokens(summary.completion_tokens)],
    ["Tổng token", tokens(summary.total_tokens)],
    ["Chi phí trung bình / request", formatCost(summary.average_cost_usd)],
    ["Latency trung bình", formatLatency(summary.average_latency_ms)],
    ["P50 latency", formatLatency(summary.p50_latency_ms)],
  ];
  return (
    <details className={styles.panel}>
      <summary className={styles.disclosure}>Số đo bổ sung</summary>
      <dl className={styles.secondaryMetrics}>
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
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
    <section className={styles.panel} aria-labelledby="overview-recent">
      <div className={styles.panelHeading}>
        <h2 id="overview-recent">Request gần đây</h2>
        <Link href={historyHref} className={styles.requestLink}>Xem tất cả trace</Link>
      </div>
      <RequestTable rows={rows} label="Bảng request gần đây" requestHref={requestHref} />
    </section>
  );
}

const qualitySourceLabels = {
  fixture: "Benchmark F05 (dữ liệu thử)",
  live: "Benchmark F05",
  imported_benchmark: "Benchmark F05 (nhập)",
};

export function ModelBreakdown({ models }: { models: ModelMetrics[] }) {
  return (
    <section className={styles.panel} aria-labelledby="overview-breakdown">
      <div className={styles.panelHeading}><h2 id="overview-breakdown">Chi tiết theo model</h2></div>
      {models.length ? (
        <div className={styles.tableViewport} tabIndex={0} role="region" aria-label="Bảng số đo theo model">
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Model</th><th scope="col">Lượt gọi</th><th scope="col">Token</th>
                <th scope="col">Chi phí</th><th scope="col">P50</th><th scope="col">P95</th><th scope="col">Chất lượng</th>
              </tr>
            </thead>
            <tbody>
              {models.map((model) => (
                <tr key={model.model_id}>
                  <th scope="row"><ModelName id={model.model_id} /></th><td>{integer.format(model.total_attempts)}</td>
                  <td>{model.total_tokens === null ? "N/A" : integer.format(model.total_tokens)}</td>
                  <td>{formatCost(model.total_cost_usd)}</td>
                  <td>{formatLatency(model.p50_latency_ms)}</td><td>{formatLatency(model.p95_latency_ms)}</td>
                  <td>{model.quality?.length
                    ? model.quality.map((item) => (
                      <div key={`${item.application_id}/${item.source}`}>
                        {decimals.format(item.score)}{" "}
                        <small title={item.source}>
                          {item.source_type ? qualitySourceLabels[item.source_type] : item.source} · <ApplicationName id={item.application_id} />
                        </small>
                      </div>
                    ))
                    : "N/A"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className={styles.empty}>Chưa có lượt gọi model.</p>
      )}
    </section>
  );
}
