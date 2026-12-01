import { Card, StatusBadge } from "@/components/ui";
import type { CallCost, GatewayMetadata } from "@/lib/f02Api";
import { ModelName, PolicyName } from "@/components/DisplayNames";
import { formatCost, requestStatus } from "@/app/_observability/format";

const show = (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? "—" : String(v));

function Row({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="flex justify-between gap-3 border-b border-[var(--line)] py-1.5 text-sm last:border-0">
      <dt className="text-[var(--muted)]">{label}</dt>
      <dd className="text-right font-medium">{value}</dd>
    </div>
  );
}

function costOfCall(call: CallCost) {
  const amount = call.estimated_cost_usd === null ? "—" : formatCost(call.estimated_cost_usd);
  if (call.status === "success") return amount;
  return `${amount} · ${call.status === "timeout" ? "Timeout" : requestStatus[call.status]}`;
}

/** Chỉ hiển thị dữ liệu backend trả về — không tự suy ra routing ở frontend. */
export function RoutingDecisionPanel({ meta }: { meta: GatewayMetadata | null }) {
  if (!meta) {
    return (
      <Card>
        <h2 className="mb-2 font-semibold">Routing Decision</h2>
        <p className="text-sm text-[var(--muted)]">Gửi một prompt để xem quyết định định tuyến.</p>
      </Card>
    );
  }
  const generation = meta.call_costs?.generation ?? [];
  const classifier = meta.call_costs?.classifier ?? [];
  const missingClassifier = meta.estimated_cost_usd === null && classifier.some(
    (call) => call.estimated_cost_usd === null,
  );
  return (
    <Card>
      <h2 className="mb-3 font-semibold">Routing Decision</h2>
      <div className="mb-3 space-y-2 rounded-md bg-[var(--canvas)] p-3">
        <div>
          <h3 className="text-xs font-medium text-[var(--muted)]">Model thực thi</h3>
          <p className="break-words font-semibold"><ModelName id={meta.actual_model} fallback="—" /></p>
        </div>
        <div>
          <h3 className="text-xs font-medium text-[var(--muted)]">Lý do chọn</h3>
          <p className="break-words text-sm">{show(meta.routing_reason)}</p>
        </div>
        {meta.fallback_used && (
          <div className="space-y-1">
            <StatusBadge tone="amber">Fallback</StatusBadge>
            <p className="break-words text-sm"><ModelName id={meta.selected_model} fallback="—" /> → <ModelName id={meta.actual_model} fallback="—" /></p>
          </div>
        )}
      </div>
      <dl>
        <Row label="Chế độ" value={meta.difficulty_source === "explicit" ? "Chọn thủ công" : "Auto routing"} />
        <Row label="Model được chọn" value={<ModelName id={meta.selected_model} fallback="—" />} />
        <Row label="Policy" value={<PolicyName version={meta.policy_version} name={meta.policy_name} fallback="—" />} />
        <Row label="Task" value={show(meta.task_type)} />
        <Row label="Difficulty" value={show(meta.difficulty)} />
        <Row
          label="Confidence"
          value={meta.classification_confidence === null ? "—" : `${Math.round(meta.classification_confidence * 100)}%`}
        />
        <Row label="Chi phí tổng" value={
          meta.estimated_cost_usd === null ? (
            <>Chưa có dữ liệu{missingClassifier && (
              <span className="mt-1 block"><StatusBadge tone="amber">Thiếu phí classifier</StatusBadge></span>
            )}</>
          ) : formatCost(meta.estimated_cost_usd)
        } />
        {generation.map((call, index) => (
          <Row key={index} label={generation.length === 1 ? "Lượt sinh" : `Lượt sinh ${index + 1}`}
            value={costOfCall(call)} />
        ))}
        {classifier.map((call, index) => (
          <Row key={index} label={classifier.length === 1 ? "Classifier" : `Classifier ${index + 1}`}
            value={costOfCall(call)} />
        ))}
        <Row label="Latency" value={meta.latency_ms == null ? "Chưa có dữ liệu" : `${meta.latency_ms} ms`} />
        <Row label="Request ID" value={<code className="break-all text-xs">{meta.request_id}</code>} />
      </dl>
    </Card>
  );
}
