import Link from "next/link";
import { useEffect, useRef } from "react";
import type { RequestTrace } from "@/lib/observability";
import { decimals, formatCost, formatLatency, integer, requestStatus, utcTime } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import traceStyles from "./requests.module.css";

type DetailResult = { data: RequestTrace } | { error: number | "network" };

function tokens(value: number | null | undefined) {
  return value == null ? "N/A" : integer.format(value);
}

export function TraceDetail({
  selectedId, result, retry, closeHref,
}: {
  selectedId?: string;
  result?: DetailResult;
  retry: () => void;
  closeHref: string;
}) {
  const panel = useRef<HTMLElement>(null);

  useEffect(() => {
    if (selectedId) {
      panel.current?.focus({ preventScroll: window.matchMedia("(min-width: 66rem)").matches });
    }
  }, [selectedId]);

  return (
    <section ref={panel} tabIndex={-1} className={styles.panel} aria-labelledby="trace-detail-heading">
      <div className={styles.panelHeading}>
        <h2 id="trace-detail-heading">
          {result && "data" in result ? `Trace ${result.data.id}` : "Chi tiết trace"}
        </h2>
        {selectedId && <Link href={closeHref} scroll={false} className={styles.requestLink}>Đóng chi tiết</Link>}
      </div>
      {!selectedId && <p className={styles.empty}>Chọn một Request ID trong bảng để xem timeline.</p>}
      {selectedId && !result && <p className={styles.empty} role="status">Đang tải chi tiết trace…</p>}
      {selectedId && result && "error" in result && (
        <div className={styles.empty} role="alert">
          {result.error === 404 ? "Không tìm thấy trace." : "Không tải được chi tiết trace. "}
          {result.error !== 404 && <button className={styles.textButton} onClick={retry}>Tải lại</button>}
        </div>
      )}
      {selectedId && result && "data" in result && <TraceTimeline trace={result.data} />}
    </section>
  );
}

function TraceTimeline({ trace }: { trace: RequestTrace }) {
  const classification = trace.classification;
  const routing = trace.routing;
  const fields = [
    ["Ứng dụng", trace.application_id],
    ["Thời điểm (UTC)", utcTime.format(new Date(trace.created_at))],
    ["Trạng thái", requestStatus[trace.status]],
    ["Loại tác vụ", classification?.task_type ?? "N/A"],
    ["Độ khó", classification?.difficulty ?? "N/A"],
    ["Độ tin cậy", classification?.confidence == null ? "N/A" : decimals.format(classification.confidence)],
    ["Policy", routing?.policy_version ?? "N/A"],
    ["Model ưu tiên", routing?.selected_model ?? "N/A"],
    ["Model trả kết quả", routing?.actual_model ?? "N/A"],
    ["Fallback", trace.fallback_used ? routing?.fallback_models.join(" → ") || "Có" : "Không"],
    ["Lý do định tuyến", routing?.reason ?? "N/A"],
    ["Token kết quả", tokens(trace.usage?.total_tokens)],
    ["Chi phí", formatCost(trace.estimated_cost_usd)],
    ["Latency", formatLatency(trace.latency_ms)],
    ["Số mục PII đã che", tokens(trace.pii_masked_count)],
    ...(trace.error_code ? [["Mã lỗi", trace.error_code]] : []),
  ];

  return (
    <div className={traceStyles.timeline}>
      <dl className={traceStyles.metadata}>
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      <h3>Các lượt gọi model</h3>
      {trace.attempts.length ? (
        <ol className={traceStyles.attempts}>
          {trace.attempts.map((attempt) => (
            <li key={attempt.attempt_number} value={attempt.attempt_number}>
              <div className={traceStyles.attemptHeading}>
                <strong>{attempt.model_id}</strong>
                <span className={styles.status} data-status={attempt.status}>
                  {attempt.status === "timeout" ? "Timeout" : requestStatus[attempt.status]}
                </span>
              </div>
              <time dateTime={attempt.dispatched_at}>{utcTime.format(new Date(attempt.dispatched_at))} UTC</time>
              <dl className={traceStyles.attemptData}>
                <div><dt>Latency</dt><dd>{formatLatency(attempt.latency_ms)}</dd></div>
                <div><dt>Token</dt><dd>{tokens(attempt.usage?.total_tokens)}</dd></div>
                <div><dt>Chi phí</dt><dd>{formatCost(attempt.estimated_cost_usd)}</dd></div>
              </dl>
              {attempt.error_code && <code className={traceStyles.errorCode}>{attempt.error_code}</code>}
            </li>
          ))}
        </ol>
      ) : <p className={traceStyles.noAttempts}>Chưa gửi lượt gọi model.</p>}
    </div>
  );
}
