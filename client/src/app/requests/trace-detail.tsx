import Link from "next/link";
import { useEffect, useRef } from "react";
import { ApplicationName, ModelName, PolicyName } from "@/components/DisplayNames";
import { CallCostValue, RequestCostTotal } from "@/components/RequestCost";
import { safetyFlagLabels, type ModelCall, type RequestTrace } from "@/lib/observability";
import { decimals, formatLatency, integer, requestStatus, utcTime } from "../_observability/format";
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
  const auxiliaryCalls = trace.auxiliary_calls ?? [];
  const attempts = routing?.fallback_models ?? [];
  const fields: [string, React.ReactNode][] = [
    ["Ứng dụng", <ApplicationName key="app" id={trace.application_id} />],
    ["Thời điểm (UTC)", utcTime.format(new Date(trace.created_at))],
    ["Trạng thái", requestStatus[trace.status]],
    ["Loại tác vụ", classification?.task_type ?? "N/A"],
    ["Độ khó", classification?.difficulty ?? "N/A"],
    ["Độ tin cậy", classification?.confidence == null ? "N/A" : decimals.format(classification.confidence)],
    ["Policy", <PolicyName key="policy" version={routing?.policy_version} />],
    ["Model ưu tiên", <ModelName key="selected" id={routing?.selected_model} />],
    ["Model trả kết quả", <ModelName key="actual" id={routing?.actual_model} />],
    ["Fallback", trace.fallback_used ? (
      attempts.length ? attempts.map((id, index) => <span key={index}>{index > 0 && " → "}<ModelName id={id} /></span>) : "Có"
    ) : "Không"],
    ["Lý do định tuyến", routing?.reason ?? "N/A"],
    ["Token kết quả", tokens(trace.usage?.total_tokens)],
    ["Chi phí tổng", <RequestCostTotal key="total-cost"
      total={trace.estimated_cost_usd} generation={trace.attempts} classifier={auxiliaryCalls} />],
    ["Latency", formatLatency(trace.latency_ms)],
    ["Số mục PII đã che", tokens(trace.pii_masked_count)],
    ["Cờ an toàn", trace.safety_flags?.length
      ? trace.safety_flags.map((flag) => safetyFlagLabels[flag] ?? flag).join(", ")
      : "Không ghi nhận"],
  ];
  if (trace.experiment) {
    const trial = trace.experiment;
    fields.push(["Thử nghiệm A/B", trial.experiment_id],
      ["Nhánh gán / nhánh chạy", `${trial.assigned_arm} / ${trial.served_arm} · ${trial.served_policy_version}`]);
    if (trial.mismatch_reason) fields.push(["Lý do đổi nhánh", trial.mismatch_reason]);
  }
  if (trace.error_code) fields.push(["Mã lỗi", trace.error_code]);

  return (
    <div className={traceStyles.timeline}>
      <dl className={traceStyles.metadata}>
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      {auxiliaryCalls.length > 0 && (
        <>
          <h3>Lượt phân loại</h3>
          <CallList calls={auxiliaryCalls} />
        </>
      )}
      <h3>Lượt sinh</h3>
      {trace.attempts.length ? <CallList calls={trace.attempts} /> : (
        <p className={traceStyles.noAttempts}>
          {trace.cache === "hit" ? "Phản hồi từ cache. Chi phí lượt sinh và lượt phân loại bằng 0." : "Chưa gửi lượt gọi model."}
        </p>
      )}
    </div>
  );
}

function CallList({ calls }: { calls: ModelCall[] }) {
  return (
    <ol className={traceStyles.attempts}>
      {calls.map((call) => (
        <li key={call.attempt_number} value={call.attempt_number}>
          <div className={traceStyles.attemptHeading}>
            <strong><ModelName id={call.model_id} /></strong>
            <span className={styles.status} data-status={call.status}>
              {call.status === "timeout" ? "Hết thời gian chờ" : requestStatus[call.status]}
            </span>
          </div>
          <time dateTime={call.dispatched_at}>{utcTime.format(new Date(call.dispatched_at))} UTC</time>
          <dl className={traceStyles.attemptData}>
            <div><dt>Latency</dt><dd>{formatLatency(call.latency_ms)}</dd></div>
            <div><dt>Token</dt><dd>{tokens(call.usage?.total_tokens)}</dd></div>
            <div><dt>Chi phí</dt><dd><CallCostValue call={call} showStatus={false} /></dd></div>
          </dl>
          {call.error_code && <code className={traceStyles.errorCode}>{call.error_code}</code>}
        </li>
      ))}
    </ol>
  );
}
