"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApplicationName, ModelName, PolicyName } from "@/components/DisplayNames";
import { Icon } from "@/components/icons";
import { CallCostValue, RequestCostTotal } from "@/components/RequestCost";
import { SlideOverDrawer, StatusBadge, btnGhost } from "@/components/ui";
import { safetyFlagLabels, type ModelCall, type RequestTrace } from "@/lib/observability";
import { decimals, formatLatency, integer, requestStatus, utcTime } from "../_observability/format";
import { tr } from "@/lib/i18n";
import { isIrtDecision, routingReasonText } from "@/lib/routingReason";
import { useDisplayNames } from "@/components/DisplayNames";

type DetailResult = { data: RequestTrace } | { error: number | "network" };

function tokens(value: number | null | undefined) {
  return value == null ? "N/A" : integer.format(value);
}

const statusTone = {
  success: "green",
  error: "red",
  cancelled: "gray",
  timeout: "amber",
} as const;

export function TraceDetail({
  selectedId,
  result,
  retry,
  closeHref,
  onPrev,
  onNext,
}: {
  selectedId?: string;
  result?: DetailResult;
  retry: () => void;
  closeHref: string;
  onPrev?: () => void;
  onNext?: () => void;
}) {
  const router = useRouter();
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!selectedId) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof HTMLInputElement || event.target instanceof HTMLTextAreaElement || event.target instanceof HTMLSelectElement) return;
      if (event.key.toLowerCase() === "j" && onNext) onNext();
      if (event.key.toLowerCase() === "k" && onPrev) onPrev();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onNext, onPrev, selectedId]);

  if (!selectedId) return null;

  const trace = result && "data" in result ? result.data : undefined;

  async function copyId() {
    if (!selectedId) return;
    try {
      await navigator.clipboard.writeText(selectedId);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1400);
    } catch {
      /* Clipboard không khả dụng. */
    }
  }

  return (
    <SlideOverDrawer
      title={<code className="font-mono text-xs">{trace?.id ?? selectedId}</code>}
      subtitle={
        trace ? (
          <span>
            <ApplicationName id={trace.application_id} /> · <PolicyName version={trace.routing?.policy_version} /> · {utcTime.format(new Date(trace.created_at))} UTC
          </span>
        ) : undefined
      }
      headerBadge={
        trace && (
          <>
            <StatusBadge tone={statusTone[trace.status] ?? "gray"}>{requestStatus[trace.status]}</StatusBadge>
            {trace.fallback_used && <StatusBadge tone="amber">Fallback</StatusBadge>}
          </>
        )
      }
      headerActions={
        <>
          <button type="button" className={`${btnGhost} h-8 px-2.5 text-xs`} onClick={() => void copyId()}>
            <Icon name={copied ? "check" : "copy"} className="h-3.5 w-3.5" />
            <span>{copied ? "Copied" : "Copy ID"}</span>
          </button>
          {(onPrev || onNext) && (
            <div className="inline-flex items-center gap-1">
              <button type="button" className="grid size-8 cursor-pointer place-items-center rounded-lg border border-[var(--line)] bg-[var(--surface)] text-[var(--muted)] hover:bg-[var(--soft)] disabled:opacity-40" disabled={!onPrev} onClick={onPrev} title="Previous trace (K)" aria-label="Previous trace">
                <Icon name="chevronUp" className="h-3.5 w-3.5" />
              </button>
              <button type="button" className="grid size-8 cursor-pointer place-items-center rounded-lg border border-[var(--line)] bg-[var(--surface)] text-[var(--muted)] hover:bg-[var(--soft)] disabled:opacity-40" disabled={!onNext} onClick={onNext} title="Next trace (J)" aria-label="Next trace">
                <Icon name="chevronDown" className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </>
      }
      onClose={() => router.push(closeHref, { scroll: false })}
      size="lg"
    >
      {!result && <p className="py-6 text-sm text-[var(--muted)]" role="status">{tr("Đang tải chi tiết trace…", "Loading trace details…")}</p>}
      {result && "error" in result && (
        <div className="rounded-lg border border-[var(--error)]/40 bg-[var(--error-bg)] p-4 text-sm text-[var(--error)]" role="alert">
          {result.error === 404 ? tr("Không tìm thấy trace.", "Trace not found.") : tr("Không tải được chi tiết trace. ", "Could not load trace details. ")}
          {result.error !== 404 && <button className="ml-2 font-semibold underline" onClick={retry}>{tr("Tải lại", "Reload")}</button>}
        </div>
      )}
      {trace && <TraceTimeline trace={trace} />}
    </SlideOverDrawer>
  );
}

function TraceTimeline({ trace }: { trace: RequestTrace }) {
  const classification = trace.classification;
  const routing = trace.routing;
  const rd = trace.routing_decision;
  const auxiliaryCalls = trace.auxiliary_calls ?? [];
  const names = useDisplayNames();
  const attempts = routing?.fallback_models ?? [];

  const fields: [string, React.ReactNode][] = [
    [tr("Ứng dụng", "Application"), <ApplicationName key="app" id={trace.application_id} />],
    [tr("Thời điểm (UTC)", "Time (UTC)"), utcTime.format(new Date(trace.created_at))],
    [tr("Trạng thái", "Status"), requestStatus[trace.status]],
    ["Policy", <PolicyName key="policy" version={routing?.policy_version} />],
    [tr("Model ưu tiên", "Preferred model"), <ModelName key="selected" id={routing?.selected_model} />],
    [tr("Model trả kết quả", "Responding model"), <ModelName key="actual" id={routing?.actual_model} />],
    [
      "Fallback",
      trace.fallback_used
        ? attempts.length
          ? attempts.map((id, index) => <span key={index}>{index > 0 && " → "}<ModelName id={id} /></span>)
          : tr("Có", "Yes")
        : tr("Không", "No"),
    ],
    [tr("Lý do định tuyến", "Routing reason"), routingReasonText({ routing_reason: routing?.reason ?? null, routing_decision: rd }, names.model) ?? "N/A"],
    [
      tr("Cờ an toàn", "Safety flags"),
      trace.safety_flags?.length ? trace.safety_flags.map((flag) => safetyFlagLabels[flag] ?? flag).join(", ") : tr("Không ghi nhận", "None recorded"),
    ],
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
  if (trace.experiment) {
    const trial = trace.experiment;
    fields.push(
      [tr("Thử nghiệm A/B", "A/B experiment"), trial.experiment_id],
      [tr("Nhánh gán / nhánh chạy", "Assigned / served arm"), `${trial.assigned_arm} / ${trial.served_arm} · ${trial.served_policy_version}`],
    );
    if (trial.mismatch_reason) fields.push([tr("Lý do đổi nhánh", "Arm change reason"), trial.mismatch_reason]);
  }
  if (trace.error_code) fields.push([tr("Mã lỗi", "Error code"), trace.error_code]);

  const jevProbs = rd ? Object.entries(rd.decision.candidate_probabilities).sort(([, a], [, b]) => b - a) : [];

  return (
    <div className="space-y-5 text-xs">
      {/* 4-Stat Summary Strip */}
      <dl className="grid grid-cols-2 divide-x divide-y divide-[var(--line)] overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] sm:grid-cols-4 sm:divide-y-0">
        <div className="p-3">
          <dt className="text-[11px] text-[var(--muted)]">{tr("Chi phí tổng", "Total cost")}</dt>
          <dd className="mt-0.5 text-sm font-bold tabular-nums">
            <RequestCostTotal total={trace.estimated_cost_usd} recorded={trace.recorded_cost_usd} generation={trace.attempts} classifier={auxiliaryCalls} />
          </dd>
        </div>
        <div className="p-3">
          <dt className="text-[11px] text-[var(--muted)]">Latency</dt>
          <dd className="mt-0.5 text-sm font-bold tabular-nums">{formatLatency(trace.latency_ms)}</dd>
        </div>
        <div className="p-3">
          <dt className="text-[11px] text-[var(--muted)]">{tr("Tổng token", "Total tokens")}</dt>
          <dd className="mt-0.5 text-sm font-bold tabular-nums">{tokens(trace.usage?.total_tokens)}</dd>
        </div>
        <div className="p-3">
          <dt className="text-[11px] text-[var(--muted)]">{tr("PII đã che", "PII masked")}</dt>
          <dd className="mt-0.5 text-sm font-bold tabular-nums">{tokens(trace.pii_masked_count)}</dd>
        </div>
      </dl>

      {/* Execution Pipeline Steps */}
      <div>
        <h3 className="mb-2 text-[13px] font-semibold text-[var(--ink)]">{tr("Luồng xử lý Gateway", "Execution Timeline")}</h3>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          <div className="rounded-lg border border-[var(--line)] p-2.5">
            <div className="font-semibold text-[var(--success)]">1. Auth & Policy</div>
            <div className="mt-0.5 truncate text-[var(--muted)]"><PolicyName version={routing?.policy_version} /></div>
          </div>
          <div className="rounded-lg border border-[var(--line)] p-2.5">
            <div className={`font-semibold ${trace.safety_flags?.length ? "text-[var(--error)]" : "text-[var(--success)]"}`}>2. Guardrail & PII</div>
            <div className="mt-0.5 text-[var(--muted)]">{tokens(trace.pii_masked_count)} PII</div>
          </div>
          <div className="rounded-lg border border-[var(--line)] p-2.5">
            <div className="font-semibold text-[var(--brand)]">
              3. {rd ? (isIrtDecision(rd) ? "IRT Router" : "Jev Router") : "Classifier"}
            </div>
            <div className="mt-0.5 truncate text-[var(--muted)]">
              {rd ? `${rd.strategy} · ${formatLatency(rd.routing_latency_ms)}` : (classification?.difficulty ?? "—")}
            </div>
          </div>
          <div className="rounded-lg border border-[var(--line)] p-2.5">
            <div className={`font-semibold ${trace.fallback_used ? "text-[var(--warning)]" : trace.status === "error" ? "text-[var(--error)]" : "text-[var(--success)]"}`}>
              4. {trace.fallback_used ? "Fallback" : "Provider"}
            </div>
            <div className="mt-0.5 truncate text-[var(--muted)]"><ModelName id={routing?.actual_model ?? routing?.selected_model} /></div>
          </div>
        </div>
      </div>

      {/* Jev Probabilities */}
      {jevProbs.length > 0 && (
        <div className="space-y-2 rounded-xl border border-[var(--line)] p-3.5">
          <h3 className="text-[13px] font-semibold text-[var(--ink)]">
            {rd && isIrtDecision(rd)
              ? tr("Xác suất trả lời đúng theo router IRT", "IRT router P(correct) per model")
              : tr("Phân phối chọn Jev (xác suất tương đối)", "Jev selection distribution")}
          </h3>
          <ul className="space-y-1.5">
            {jevProbs.map(([modelId, prob]) => (
              <li key={modelId} className="space-y-0.5">
                <div className="flex justify-between">
                  <ModelName id={modelId} fallback={modelId} />
                  <span className="font-semibold tabular-nums">{Math.round(prob * 100)}%</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-[var(--surface-subtle)]">
                  <div className="h-full bg-[var(--brand)]" style={{ width: `${Math.round(prob * 100)}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Auxiliary & Generation Calls */}
      {auxiliaryCalls.length > 0 && (
        <div className="space-y-2">
          <h3 className="text-[13px] font-semibold text-[var(--ink)]">
            {rd ? tr("Lượt định tuyến", "Routing calls") : tr("Lượt phân loại", "Classification calls")}
          </h3>
          <CallList calls={auxiliaryCalls} />
        </div>
      )}

      <div className="space-y-2">
        <h3 className="text-[13px] font-semibold text-[var(--ink)]">{tr("Lượt sinh", "Generation calls")} ({trace.attempts.length})</h3>
        {trace.attempts.length ? (
          <CallList calls={trace.attempts} />
        ) : (
          <p className="rounded-lg border border-dashed border-[var(--line)] p-3 text-[var(--muted)]">
            {trace.cache === "hit"
              ? tr("Phản hồi từ cache. Chi phí lượt sinh và lượt phân loại bằng 0.", "Served from cache. Generation and classification costs are 0.")
              : tr("Chưa gửi lượt gọi model.", "No model call sent.")}
          </p>
        )}
      </div>

      {/* Metadata Details */}
      <div className="space-y-2 rounded-xl border border-[var(--line)] p-3.5">
        <h3 className="text-[13px] font-semibold text-[var(--ink)]">{tr("Metadata chi tiết", "Detailed metadata")}</h3>
        <dl className="divide-y divide-[var(--line)]">
          {fields.map(([name, value]) => (
            <div key={name} className="flex items-start justify-between gap-4 py-1.5">
              <dt className="shrink-0 text-[var(--muted)]">{name}</dt>
              <dd className="break-words text-right font-medium">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
    </div>
  );
}

function CallList({ calls }: { calls: ModelCall[] }) {
  return (
    <ol className="space-y-2">
      {calls.map((call) => (
        <li
          key={call.attempt_number}
          className={`rounded-xl border p-3 ${
            call.status === "error" || call.status === "timeout"
              ? "border-[var(--error)]/40 bg-[var(--error-bg)]"
              : "border-[var(--line)] bg-[var(--surface)]"
          }`}
        >
          <div className="flex items-center justify-between gap-2">
            <div className="min-w-0 font-semibold">
              #{call.attempt_number} · <ModelName id={call.model_id} />
            </div>
            <StatusBadge tone={statusTone[call.status] ?? "gray"}>
              {call.status === "timeout" ? tr("Hết thời gian chờ", "Timed out") : requestStatus[call.status]}
            </StatusBadge>
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-[var(--muted)] tabular-nums">
            <time dateTime={call.dispatched_at}>{utcTime.format(new Date(call.dispatched_at))} UTC</time>
            <span>·</span>
            <span>{formatLatency(call.latency_ms)}</span>
            <span>·</span>
            <span>{tokens(call.usage?.total_tokens)} tok</span>
            <span>·</span>
            <span><CallCostValue call={call} showStatus={false} /></span>
          </div>
          {call.error_code && <code className="mt-1.5 block font-mono text-[11px] text-[var(--error)]">{call.error_code}</code>}
        </li>
      ))}
    </ol>
  );
}
