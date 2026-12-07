import Link from "next/link";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { requestHistoryHref, type MetricsFilters, type MetricsSummary, type ModelMetrics, type RequestHistoryItem } from "@/lib/observability";
import { decimals, formatCost, formatLatency, formatRate, integer } from "../_observability/format";
import { RequestTable } from "../_observability/request-table";
import styles from "../_observability/dashboard.module.css";
import { tr } from "@/lib/i18n";
import { EmptyState } from "@/components/ui";

function classifierLine({ classifier_cost_usd, classifier_cost_coverage: coverage }: MetricsSummary) {
  if (classifier_cost_usd === undefined) return undefined;
  const partial = coverage && coverage.available < coverage.total
    ? tr(` · ${coverage.available}/${coverage.total} lượt có phí`, ` · ${coverage.available}/${coverage.total} calls with cost`) : "";
  return tr(`trong đó classifier: ${formatCost(classifier_cost_usd)}${partial}`, `including classifier: ${formatCost(classifier_cost_usd)}${partial}`);
}

export function MetricsStrip({ summary, filters }: { summary: MetricsSummary; filters: MetricsFilters }) {
  const { coverage } = summary;
  const metrics = [
    { name: "Requests", value: integer.format(summary.total_requests), detail: tr(`${formatRate(summary.success_rate)} thành công`, `${formatRate(summary.success_rate)} successful`) },
    {
      name: tr("Chi phí ước tính", "Estimated cost"),
      value: formatCost(summary.total_cost_usd),
      detail: tr(`${coverage.cost_attempts.available}/${coverage.cost_attempts.total} lượt có chi phí`, `${coverage.cost_attempts.available}/${coverage.cost_attempts.total} calls with cost`),
      extra: classifierLine(summary),
    },
    {
      name: "P95 latency",
      value: formatLatency(summary.p95_latency_ms),
      detail: tr(`${coverage.latency.available}/${coverage.latency.total} request có số đo`, `${coverage.latency.available}/${coverage.latency.total} requests measured`),
    },
    { name: tr("Tỷ lệ lỗi", "Error rate"), value: formatRate(summary.error_rate), detail: tr(`${summary.error_count} request lỗi`, `${summary.error_count} failed requests`),
      href: requestHistoryHref({ ...filters, status: "error" }), action: tr("Xem request lỗi", "View failed requests") },
    { name: "Fallback", value: formatRate(summary.fallback_rate), detail: tr(`${summary.fallback_count} request fallback`, `${summary.fallback_count} fallback requests`),
      href: requestHistoryHref({ ...filters, fallback_used: true }), action: tr("Xem request fallback", "View fallback requests") },
  ];

  return (
    <dl className={styles.metrics} aria-label={tr("Chỉ số tổng quan", "Summary metrics")}>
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
  const fields = [
    ["Hit", cache?.hits, tr("Trả lời ngay từ cache", "Answered from cache")],
    ["Miss", cache?.misses, tr("Gọi model rồi lưu cache", "Called a model, then cached")],
    ["Bypass", cache?.bypasses, tr("Không dùng cache", "Cache not used")],
  ] as const;
  const total = fields.reduce((sum, [, count]) => sum + (count ?? 0), 0);
  return <section className={styles.panel} aria-labelledby="overview-cache">
    <div className={styles.panelHeading}>
      <h2 id="overview-cache">Cache Gateway</h2>
      <span>{cache ? tr("Request trả lời từ cache", "Requests answered from cache") : tr("Chưa có dữ liệu cache từ API", "No cache data from the API yet")}</span>
    </div>
    <div className={styles.cacheBody}>
      <p className={styles.cacheRate}>
        <strong>{cache ? formatRate(cache.hit_rate) : "N/A"}</strong>
        <span>{tr("tỷ lệ hit", "hit rate")}</span>
      </p>
      <div className={styles.cacheBar} aria-hidden="true">
        {total > 0 && fields.map(([label, count]) => count ? <span key={label} data-kind={label} style={{ flexGrow: count }} /> : null)}
      </div>
      <dl className={styles.cacheLegend}>
        {fields.map(([label, count, hint]) => <div key={label} data-kind={label}>
          <dt>{label}<small>{hint}</small></dt>
          <dd>{count === undefined ? "N/A" : integer.format(count)}</dd>
        </div>)}
      </dl>
    </div>
  </section>;
}

export function ScopeMeasurements({ summary }: { summary: MetricsSummary }) {
  const tokens = (value: number | null) => value === null ? "N/A" : integer.format(value);
  const fields = [
    ["Token input", tokens(summary.prompt_tokens)],
    ["Token output", tokens(summary.completion_tokens)],
    [tr("Tổng token", "Total tokens"), tokens(summary.total_tokens)],
    [tr("Chi phí trung bình / request", "Average cost / request"), formatCost(summary.average_cost_usd)],
    [tr("Latency trung bình", "Average latency"), formatLatency(summary.average_latency_ms)],
    ["P50 latency", formatLatency(summary.p50_latency_ms)],
  ];
  return (
    <details className={styles.panel}>
      <summary className={styles.disclosure}>{tr("Số đo bổ sung", "Additional metrics")}</summary>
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
        <h2 id="overview-recent">{tr("Request gần đây", "Recent requests")}</h2>
        <Link href={historyHref} className={styles.requestLink}>{tr("Xem tất cả trace", "View all traces")}</Link>
      </div>
      <RequestTable rows={rows} label={tr("Bảng request gần đây", "Recent requests table")} requestHref={requestHref} />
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
    <section className={styles.panel} aria-labelledby="overview-breakdown">
      <div className={styles.panelHeading}><h2 id="overview-breakdown">{tr("Chi tiết theo model", "Breakdown by model")}</h2></div>
      {models.length ? (
        <div className={styles.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng số đo theo model", "Metrics by model table")}>
          <table className={styles.table}>
            <thead>
              <tr>
                <th scope="col">Model</th><th scope="col">{tr("Lượt gọi", "Calls")}</th><th scope="col">Token</th>
                <th scope="col">{tr("Chi phí", "Cost")}</th><th scope="col">P50</th><th scope="col">P95</th><th scope="col">{tr("Chất lượng", "Quality")}</th>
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
        <EmptyState href="/playground" action={tr("Gửi thử trong Playground", "Try one in the Playground")}>{tr("Chưa có lượt gọi model.", "No model calls yet.")}</EmptyState>
      )}
    </section>
  );
}
