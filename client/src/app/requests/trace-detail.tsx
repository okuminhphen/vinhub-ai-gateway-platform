import Link from "next/link";
import { useEffect, useRef } from "react";
import { ApplicationName, ModelName, PolicyName } from "@/components/DisplayNames";
import { CallCostValue, RequestCostTotal } from "@/components/RequestCost";
import { safetyFlagLabels, type ModelCall, type RequestTrace } from "@/lib/observability";
import { decimals, formatLatency, integer, requestStatus, utcTime } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import traceStyles from "./requests.module.css";
import { tr } from "@/lib/i18n";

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
          {result && "data" in result ? `Trace ${result.data.id}` : tr("Chi tiết trace", "Trace details")}
        </h2>
        {selectedId && <Link href={closeHref} scroll={false} className={styles.requestLink}>{tr("Đóng chi tiết", "Close details")}</Link>}
      </div>
      {!selectedId && <p className={styles.empty}>{tr("Chọn một Request ID trong bảng để xem timeline.", "Select a Request ID in the table to see its timeline.")}</p>}
      {selectedId && !result && <p className={styles.empty} role="status">{tr("Đang tải chi tiết trace…", "Loading trace details…")}</p>}
      {selectedId && result && "error" in result && (
        <div className={styles.empty} role="alert">
          {result.error === 404 ? tr("Không tìm thấy trace.", "Trace not found.") : tr("Không tải được chi tiết trace. ", "Could not load trace details. ")}
          {result.error !== 404 && <button className={styles.textButton} onClick={retry}>{tr("Tải lại", "Reload")}</button>}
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
    [tr("Ứng dụng", "Application"), <ApplicationName key="app" id={trace.application_id} />],
    [tr("Thời điểm (UTC)", "Time (UTC)"), utcTime.format(new Date(trace.created_at))],
    [tr("Trạng thái", "Status"), requestStatus[trace.status]],
    [tr("Loại tác vụ", "Task type"), classification?.task_type ?? "N/A"],
    [tr("Độ khó", "Difficulty"), classification?.difficulty ?? "N/A"],
    [tr("Độ tin cậy", "Confidence"), classification?.confidence == null ? tr("Không áp dụng", "N/A") : decimals.format(classification.confidence)],
    ["Policy", <PolicyName key="policy" version={routing?.policy_version} />],
    [tr("Model ưu tiên", "Preferred model"), <ModelName key="selected" id={routing?.selected_model} />],
    [tr("Model trả kết quả", "Responding model"), <ModelName key="actual" id={routing?.actual_model} />],
    ["Fallback", trace.fallback_used ? (
      attempts.length ? attempts.map((id, index) => <span key={index}>{index > 0 && " → "}<ModelName id={id} /></span>) : tr("Có", "Yes")
    ) : tr("Không", "No")],
    [tr("Lý do định tuyến", "Routing reason"), routing?.reason ?? "N/A"],
    [tr("Token kết quả", "Output tokens"), tokens(trace.usage?.total_tokens)],
    [tr("Chi phí tổng", "Total cost"), <RequestCostTotal key="total-cost"
      total={trace.estimated_cost_usd} generation={trace.attempts} classifier={auxiliaryCalls} />],
    ["Latency", formatLatency(trace.latency_ms)],
    [tr("Số mục PII đã che", "PII items masked"), tokens(trace.pii_masked_count)],
    [tr("Cờ an toàn", "Safety flags"), trace.safety_flags?.length
      ? trace.safety_flags.map((flag) => safetyFlagLabels[flag] ?? flag).join(", ")
      : tr("Không ghi nhận", "None recorded")],
  ];
  if (trace.experiment) {
    const trial = trace.experiment;
    fields.push([tr("Thử nghiệm A/B", "A/B experiment"), trial.experiment_id],
      [tr("Nhánh gán / nhánh chạy", "Assigned / served arm"), `${trial.assigned_arm} / ${trial.served_arm} · ${trial.served_policy_version}`]);
    if (trial.mismatch_reason) fields.push([tr("Lý do đổi nhánh", "Arm change reason"), trial.mismatch_reason]);
  }
  if (trace.error_code) fields.push([tr("Mã lỗi", "Error code"), trace.error_code]);

  return (
    <div className={traceStyles.timeline}>
      <dl className={traceStyles.metadata}>
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      {auxiliaryCalls.length > 0 && (
        <>
          <h3>{tr("Lượt phân loại", "Classification calls")}</h3>
          <CallList calls={auxiliaryCalls} />
        </>
      )}
      <h3>{tr("Lượt sinh", "Generation calls")}</h3>
      {trace.attempts.length ? <CallList calls={trace.attempts} /> : (
        <p className={traceStyles.noAttempts}>
          {trace.cache === "hit" ? tr("Phản hồi từ cache. Chi phí lượt sinh và lượt phân loại bằng 0.", "Served from cache. Generation and classification costs are 0.") : tr("Chưa gửi lượt gọi model.", "No model call sent.")}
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
              {call.status === "timeout" ? tr("Hết thời gian chờ", "Timed out") : requestStatus[call.status]}
            </span>
          </div>
          <time dateTime={call.dispatched_at}>{utcTime.format(new Date(call.dispatched_at))} UTC</time>
          <dl className={traceStyles.attemptData}>
            <div><dt>Latency</dt><dd>{formatLatency(call.latency_ms)}</dd></div>
            <div><dt>Token</dt><dd>{tokens(call.usage?.total_tokens)}</dd></div>
            <div><dt>{tr("Chi phí", "Cost")}</dt><dd><CallCostValue call={call} showStatus={false} /></dd></div>
          </dl>
          {call.error_code && <code className={traceStyles.errorCode}>{call.error_code}</code>}
        </li>
      ))}
    </ol>
  );
}
