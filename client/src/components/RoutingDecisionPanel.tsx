import { Card, StatusBadge } from "@/components/ui";
import type { GatewayMetadata } from "@/lib/f02Api";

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
export function RoutingDecisionPanel({ meta }: { meta: GatewayMetadata | null }) {
  if (!meta) {
    return (
      <Card>
        <h2 className="mb-2 font-semibold">Routing Decision</h2>
        <p className="text-sm text-[var(--muted)]">Gửi một prompt để xem quyết định định tuyến.</p>
      </Card>
    );
  }
  return (
    <Card>
      <h2 className="mb-2 font-semibold">Routing Decision</h2>
      <dl>
        <Row label="Task" value={show(meta.task_type)} />
        <Row label="Difficulty" value={show(meta.difficulty)} />
        <Row
          label="Confidence"
          value={meta.classification_confidence === null ? "—" : `${Math.round(meta.classification_confidence * 100)}%`}
        />
        <Row label="Selected model" value={show(meta.selected_model)} />
        <Row label="Actual model" value={show(meta.actual_model)} />
        <Row label="Why" value={show(meta.routing_reason)} />
        <Row
          label="Fallback"
          value={
            meta.fallback_used ? (
              <span>
                <StatusBadge tone="amber">triggered</StatusBadge> {show(meta.selected_model)} → {show(meta.actual_model)}
              </span>
            ) : (
              <StatusBadge tone="gray">not triggered</StatusBadge>
            )
          }
        />
        <Row label="Policy" value={show(meta.policy_version)} />
        <Row label="Estimated cost" value={meta.estimated_cost_usd === null ? "—" : `$${meta.estimated_cost_usd}`} />
        <Row label="Latency" value={meta.latency_ms === null ? "—" : `${meta.latency_ms} ms`} />
        <Row label="Request ID" value={<code className="break-all text-xs">{meta.request_id}</code>} />
      </dl>
    </Card>
  );
}
