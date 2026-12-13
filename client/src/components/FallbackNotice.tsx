import type { ReactNode } from "react";
import { attemptChain } from "../lib/routingReason";
import type { AttemptLike } from "../lib/routingReason";
import { tr } from "../lib/i18n";

type Props = {
  calls?: readonly AttemptLike[];
  preferredModel: string | null;
  actualModel: string | null;
  renderModel?: (id: string) => ReactNode;
};
const plain = (id: string) => id;

function elapsed(ms: number | null | undefined): string {
  if (ms == null) return "";
  if (ms < 1000) return ` · ${ms} ms`;
  const seconds = new Intl.NumberFormat(tr("vi-VN", "en-US"), { maximumFractionDigits: 3 }).format(ms / 1000);
  return ` · ${seconds} ${tr("giây", "s")}`;
}

/** Khối cảnh báo trong panel: chuỗi lượt gọi theo thứ tự và kết quả từng lượt. */
export function FallbackChain({ calls, preferredModel, actualModel, renderModel = plain }: Props) {
  const chain = attemptChain(calls);
  return (
    <div role="status" className="space-y-1 rounded-md border border-[var(--warn,#b7791f)] bg-[var(--soft)] px-3 py-2 text-sm">
      <p className="font-semibold">{tr("Câu trả lời đến từ model dự phòng", "This answer came from a fallback model")}</p>
      {chain ? (
        <ol className="list-decimal space-y-1.5 pl-4">
          {chain.map((step, index) => (
            <li key={index} className="break-words">
              {renderModel(step.modelId)}
              <span className="block text-xs text-[var(--muted)]">{step.outcome}{elapsed(step.latencyMs)}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="break-words">{preferredModel ? renderModel(preferredModel) : "—"} → {actualModel ? renderModel(actualModel) : "—"}</p>
      )}
    </div>
  );
}

/** Dòng cảnh báo dưới câu trả lời trong khung chat. */
export function FallbackLine({ calls, preferredModel, actualModel, renderModel = plain }: Props) {
  const chain = attemptChain(calls);
  const failed = chain?.find((step) => step.modelId === preferredModel && !step.ok);
  const completed = chain?.find((step) => step.modelId === actualModel && step.ok);
  return (
    <p role="status" className="text-xs text-[var(--muted)]">
      {tr("Model ưu tiên ", "The preferred model ")}
      <strong>{preferredModel ? renderModel(preferredModel) : "—"}</strong>
      {failed
        ? tr(` không dùng được (${failed.outcome}${elapsed(failed.latencyMs)}). `, ` was unavailable (${failed.outcome}${elapsed(failed.latencyMs)}). `)
        : tr(" không dùng được. ", " was unavailable. ")}
      {tr("Câu trả lời này đến từ ", "This answer came from ")}
      <strong>{actualModel ? renderModel(actualModel) : "—"}</strong>{elapsed(completed?.latencyMs)}.
    </p>
  );
}
