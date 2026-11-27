import Link from "next/link";
import { useEffect, useRef } from "react";
import { ApplicationName, ModelName, PolicyName, useDisplayNames } from "@/components/DisplayNames";
import { CallCostValue, RequestCostTotal } from "@/components/RequestCost";
import { safetyFlagLabels, type ModelCall, type RequestTrace } from "@/lib/observability";
import { decimals, formatLatency, integer, requestStatus, utcTime } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
import traceStyles from "./requests.module.css";
import { tr } from "@/lib/i18n";
import { isIrtDecision, routingReasonText } from "@/lib/routingReason";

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
  const detailReady = result !== undefined;

  useEffect(() => {
    if (selectedId && panel.current) {
      panel.current.focus({ preventScroll: true });
      panel.current.scrollIntoView({ block: "start" });
    }
  }, [selectedId, detailReady]);

  return (
    <section ref={panel} tabIndex={-1} className={styles.panel} aria-labelledby="trace-detail-heading">
      <div className={styles.panelHeading}>
        <h2 id="trace-detail-heading">
          {result && "data" in result ? `Trace ${result.data.id}` : tr("Chi tiết trace", "Trace details")}
        </h2>
        {selectedId && <Link href={closeHref + "#trace-list"} className={styles.requestLink}>{tr("Đóng chi tiết", "Close details")}</Link>}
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
  const rd = trace.routing_decision;
  const auxiliaryCalls = trace.auxiliary_calls ?? [];
  const names = useDisplayNames();
  const modelNames = trace.names?.models;
  const attempts = routing?.fallback_models ?? [];
  const fields: [string, React.ReactNode][] = [
    [tr("Ứng dụng", "Application"), <ApplicationName key="app" id={trace.application_id} traceNames={trace.names?.applications} />],
    [tr("Thời điểm (UTC)", "Time (UTC)"), utcTime.format(new Date(trace.created_at))],
    [tr("Trạng thái", "Status"), requestStatus[trace.status]],
  ];
  if (rd) {
    fields.push(
      [isIrtDecision(rd) ? tr("Chiến lược router", "Router strategy") : tr("Chiến lược Jev", "Jev strategy"), rd.strategy],
      [tr("Nguồn quyết định", "Decision source"), rd.decision.source],
      [tr("Ứng viên hợp lệ", "Eligible models"), `${rd.decision.candidate_count}`],
      [
        isIrtDecision(rd) ? tr("Xác suất trả lời đúng (IRT)", "P(correct) (IRT)") : tr("Xác suất chọn (Jev)", "Jev selection prob."),
        rd.decision.selection_probability == null
          ? "N/A"
          : `${Math.round(rd.decision.selection_probability * 100)}%`,
      ],
      [isIrtDecision(rd) ? tr("Độ trễ router", "Router latency") : tr("Độ trễ Jev", "Jev latency"), formatLatency(rd.routing_latency_ms)],
    );
  } else if (classification) {
    fields.push(
      [tr("Loại tác vụ", "Task type"), classification.task_type ?? "N/A"],
      [tr("Độ khó", "Difficulty"), classification.difficulty ?? "N/A"],
      [tr("Độ tin cậy", "Confidence"), classification.confidence == null ? "N/A" : decimals.format(classification.confidence)],
    );
  }
  fields.push(
    ["Policy", <PolicyName key="policy" version={routing?.policy_version} />],
    [tr("Model ưu tiên", "Preferred model"), <ModelName key="selected" id={routing?.selected_model} traceNames={modelNames} />],
    [tr("Model trả kết quả", "Responding model"), <ModelName key="actual" id={routing?.actual_model} traceNames={modelNames} />],
    [tr("Dự phòng", "Fallback"), trace.fallback_used ? (
      attempts.length ? attempts.map((id, index) => <span key={index}>{index > 0 && " → "}<ModelName id={id} traceNames={modelNames} /></span>) : tr("Có", "Yes")
    ) : tr("Không", "No")],
    [tr("Lý do định tuyến", "Routing reason"),
      routingReasonText({ routing_reason: routing?.reason ?? null, routing_decision: rd }, names.model) ?? "N/A"],
    [tr("Token kết quả", "Output tokens"), tokens(trace.usage?.total_tokens)],
    [tr("Chi phí tổng", "Total cost"), <RequestCostTotal key="total-cost"
      total={trace.estimated_cost_usd} generation={trace.attempts} classifier={auxiliaryCalls} />],
    [tr("Độ trễ", "Latency"), formatLatency(trace.latency_ms)],
    [tr("Số mục PII đã che", "PII items masked"), tokens(trace.pii_masked_count)],
    [tr("Cờ an toàn", "Safety flags"), trace.safety_flags?.length
      ? trace.safety_flags.map((flag) => safetyFlagLabels[flag] ?? flag).join(", ")
      : tr("Không ghi nhận", "None recorded")],
  );
  if (trace.experiment) {
    const trial = trace.experiment;
    fields.push([tr("Thử nghiệm A/B", "A/B experiment"), trial.experiment_id],
      [tr("Nhánh gán / nhánh chạy", "Assigned / served arm"), `${trial.assigned_arm} / ${trial.served_arm} · ${trial.served_policy_version}`]);
    if (trial.mismatch_reason) fields.push([tr("Lý do đổi nhánh", "Arm change reason"), trial.mismatch_reason]);
  }
  if (trace.error_code) fields.push([tr("Mã lỗi", "Error code"), trace.error_code]);

  const jevProbs = rd ? Object.entries(rd.decision.candidate_probabilities).sort(([, a], [, b]) => b - a) : [];

  return (
    <div className={traceStyles.timeline}>
      <dl className={traceStyles.metadata}>
        {fields.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}
      </dl>
      {jevProbs.length > 0 && (
        <div>
          <h3>{isIrtDecision(rd)
            ? tr("Xác suất trả lời đúng theo router IRT", "IRT router P(correct) per model")
            : tr("Phân phối chọn Jev (xác suất tương đối)", "Jev selection distribution")}</h3>
          <ul className="space-y-1.5 text-xs">
            {jevProbs.map(([modelId, prob]) => (
              <li key={modelId} className="space-y-0.5">
                <div className="flex justify-between">
                  <ModelName id={modelId} fallback={modelId} />
                  <span>{Math.round(prob * 100)}%</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-[var(--soft)]">
                  <div className="h-full bg-[var(--brand)]" style={{ width: `${Math.round(prob * 100)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
      {auxiliaryCalls.length > 0 && (
        <>
          <h3>{rd ? tr("Lượt định tuyến", "Routing calls") : tr("Lượt phân loại", "Classification calls")}</h3>
          <CallList calls={auxiliaryCalls} modelNames={modelNames} />
        </>
      )}
      <h3>{tr("Lượt sinh", "Generation calls")}</h3>
      {trace.attempts.length ? <CallList calls={trace.attempts} modelNames={modelNames} /> : (
        <p className={traceStyles.noAttempts}>
          {trace.cache === "hit" ? tr("Phản hồi từ cache. Chi phí lượt sinh và lượt phân loại bằng 0.", "Served from cache. Generation and classification costs are 0.") : tr("Chưa gửi lượt gọi model.", "No model call sent.")}
        </p>
      )}
    </div>
  );
}

function CallList({ calls, modelNames }: { calls: ModelCall[]; modelNames?: Record<string, string> }) {
  return (
    <ol className={traceStyles.attempts}>
      {calls.map((call) => (
        <li key={call.attempt_number} value={call.attempt_number}>
          <div className={traceStyles.attemptHeading}>
            <strong><ModelName id={call.model_id} traceNames={modelNames} /></strong>
            <span className={styles.status} data-status={call.status}>
              {call.status === "timeout" ? tr("Hết thời gian chờ", "Timed out") : requestStatus[call.status]}
            </span>
          </div>
          <time dateTime={call.dispatched_at}>{utcTime.format(new Date(call.dispatched_at))} UTC</time>
          <dl className={traceStyles.attemptData}>
            <div><dt>{tr("Độ trễ", "Latency")}</dt><dd>{formatLatency(call.latency_ms)}</dd></div>
            <div><dt>Token</dt><dd>{tokens(call.usage?.total_tokens)}</dd></div>
            <div><dt>{tr("Chi phí", "Cost")}</dt><dd><CallCostValue call={call} showStatus={false} /></dd></div>
          </dl>
          {call.error_code && <code className={traceStyles.errorCode}>{call.error_code}</code>}
        </li>
      ))}
    </ol>
  );
}
