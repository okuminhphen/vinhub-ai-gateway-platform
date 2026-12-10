import { Card, StatusBadge } from "@/components/ui";
import type { GatewayMetadata } from "@/lib/f02Api";
import { ModelName, PolicyName } from "@/components/DisplayNames";
import { CallCostValue, RequestCostTotal } from "@/components/RequestCost";
import { FallbackChain } from "@/components/FallbackNotice";
import { tr } from "@/lib/i18n";
import { describeExclusion } from "@/lib/noRoute";
import { isIrtDecision, routingReasonText } from "@/lib/routingReason";
import { useDisplayNames } from "@/components/DisplayNames";

const show = (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? "—" : String(v));

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-b border-[var(--line)] py-1.5 text-sm last:border-0">
      <dt className="text-[var(--muted)]">{label}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  );
}

/** Chỉ hiển thị dữ liệu backend trả về — không tự suy ra routing ở frontend. */
/** `framed=false` khi panel đã nằm trong một khung khác, ví dụ tab bên phải của Playground. */
export function RoutingDecisionPanel({ meta, framed = true }: { meta: GatewayMetadata | null; framed?: boolean }) {
  const Frame = framed ? Card : Plain;
  const names = useDisplayNames();
  if (!meta) {
    return (
      <Frame>
        <h2 className="mb-2 font-semibold">Routing Decision</h2>
        <p className="text-sm text-[var(--muted)]">{tr("Gửi một prompt để xem quyết định định tuyến.", "Send a prompt to see the routing decision.")}</p>
      </Frame>
    );
  }
  const generation = meta.call_costs?.generation ?? [];
  const classifier = meta.call_costs?.classifier ?? [];
  return (
    <Frame>
      <h2 className="mb-3 font-semibold">Routing Decision</h2>
      <div className="mb-3 space-y-2 rounded-md bg-[var(--canvas)] p-3">
        <div>
          <h3 className="text-xs font-medium text-[var(--muted)]">{tr("Model thực thi", "Executing model")}</h3>
          <p className="break-words font-semibold"><ModelName id={meta.actual_model} fallback="—" /></p>
        </div>
        <div>
          <h3 className="text-xs font-medium text-[var(--muted)]">{tr("Lý do chọn", "Reason")}</h3>
          <p className="break-words text-sm">{show(routingReasonText(meta, names.model))}</p>
        </div>
        {meta.fallback_used && (
          <div className="space-y-1">
            <StatusBadge tone="amber">Fallback</StatusBadge>
            <FallbackChain
              calls={generation} preferredModel={meta.selected_model} actualModel={meta.actual_model}
              renderModel={(id) => <ModelName id={id} />}
            />
          </div>
        )}
      </div>
      <dl>
        <Row label={tr("Chế độ", "Mode")} value={meta.difficulty_source === "explicit" ? tr("Chọn thủ công", "Manual selection") : meta.routing_decision ? (meta.routing_decision.strategy.startsWith("irt_router") ? "IRT Router v3" : "Dynamic Jev Routing") : "Auto routing"} />
        <Row label={tr("Model được chọn", "Selected model")} value={<ModelName id={meta.selected_model} fallback="—" />} />
        <Row label="Policy" value={<PolicyName version={meta.policy_version} name={meta.policy_name} fallback="—" />} />
        {meta.routing_decision ? (
          <>
            <Row label={tr("Chiến lược", "Strategy")} value={meta.routing_decision.strategy} />
            <Row label={tr("Nguồn quyết định", "Decision source")} value={meta.routing_decision.decision.source} />
            <Row label={tr("Ứng viên hợp lệ", "Eligible candidates")} value={`${meta.routing_decision.decision.candidate_count}`} />
            <Row
              label={isIrtDecision(meta.routing_decision)
                ? tr("Xác suất trả lời đúng (IRT)", "P(correct) (IRT)")
                : tr("Xác suất chọn (Jev)", "Jev selection prob.")}
              value={
                meta.routing_decision.decision.selection_probability == null
                  ? "—"
                  : `${Math.round(meta.routing_decision.decision.selection_probability * 100)}%`
              }
            />
            <Row label={tr("Độ trễ routing", "Routing overhead")} value={`${meta.routing_decision.routing_latency_ms} ms`} />
          </>
        ) : (
          <>
            <Row label="Task" value={show(meta.task_type)} />
            <Row label="Difficulty" value={show(meta.difficulty)} />
            <Row
              label="Confidence"
              value={meta.classification_confidence === null ? "—" : `${Math.round(meta.classification_confidence * 100)}%`}
            />
          </>
        )}
        <Row label={tr("Chi phí tổng", "Total cost")} value={
          <RequestCostTotal total={meta.estimated_cost_usd} generation={generation} classifier={classifier} />
        } />
        {generation.map((call, index) => (
          <Row key={index} label={generation.length === 1 ? tr("Lượt sinh", "Generation calls") : tr(`Lượt sinh ${index + 1}`, `Generation call ${index + 1}`)}
            value={<CallCostValue call={call} />} />
        ))}
        {classifier.map((call, index) => (
          <Row key={index} label={classifier.length === 1 ? tr("Lượt phân loại", "Classification calls") : tr(`Lượt phân loại ${index + 1}`, `Classification call ${index + 1}`)}
            value={<CallCostValue call={call} />} />
        ))}
        <Row label="Latency" value={meta.latency_ms == null ? tr("Chưa có dữ liệu", "No data") : `${meta.latency_ms} ms`} />
        <Row label="Request ID" value={<code className="break-all text-xs">{meta.request_id}</code>} />
      </dl>
      {meta.routing_decision && Object.keys(meta.routing_decision.decision.candidate_probabilities).length > 0 && (
        <div className="mt-3 space-y-1.5 border-t border-[var(--line)] pt-3">
          <p className="text-xs font-semibold uppercase text-[var(--muted)]">
            {isIrtDecision(meta.routing_decision)
              ? tr("Xác suất trả lời đúng theo router IRT (router chọn theo P − λ × giá, không chỉ P)",
                "IRT router P(correct) per model (choice uses P − λ × price, not P alone)")
              : tr("Phân phối chọn Jev (không phải điểm chất lượng)", "Jev selection distribution (relative preference)")}
          </p>
          {Object.entries(meta.routing_decision.decision.candidate_probabilities)
            .sort(([, a], [, b]) => b - a)
            .map(([modelId, prob]) => (
              <div key={modelId} className="space-y-0.5 text-xs">
                <div className="flex justify-between">
                  <ModelName id={modelId} fallback={modelId} />
                  <span>{Math.round(prob * 100)}%</span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-[var(--soft)]">
                  <div className="h-full bg-[var(--brand)]" style={{ width: `${Math.round(prob * 100)}%` }} />
                </div>
              </div>
            ))}
        </div>
      )}
      {meta.routing_decision && meta.routing_decision.excluded_models.length > 0 && (
        <div className="mt-3 space-y-1 border-t border-[var(--line)] pt-3 text-xs">
          <p className="font-semibold uppercase text-[var(--muted)]">{tr("Ứng viên bị loại", "Excluded candidates")}</p>
          <ul className="space-y-1 text-[var(--muted)]">
            {meta.routing_decision.excluded_models.map((item) => (
              <li key={item.model_id}>
                <ModelName id={item.model_id} />: {describeExclusion(item.reason).label}
              </li>
            ))}
          </ul>
        </div>
      )}
    </Frame>
  );
}

function Plain({ children }: { children: React.ReactNode }) {
  return <div>{children}</div>;
}
