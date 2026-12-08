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

/** Khối cảnh báo trong panel: chuỗi lượt gọi theo thứ tự và kết quả từng lượt. */
export function FallbackChain({ calls, preferredModel, actualModel, renderModel = plain }: Props) {
  const chain = attemptChain(calls);
  return (
    <div role="status" className="space-y-1 rounded-md border border-[var(--warn,#b7791f)] bg-[var(--soft)] px-3 py-2 text-sm">
      <p className="font-semibold">{tr("Câu trả lời đến từ model dự phòng", "This answer came from a fallback model")}</p>
      {chain ? (
        <p className="break-words">
          {chain.map((step, index) => (
            <span key={index}>{index > 0 && " → "}{renderModel(step.modelId)}: {step.outcome}</span>
          ))}
        </p>
      ) : (
        <p className="break-words">{preferredModel ? renderModel(preferredModel) : "—"} → {actualModel ? renderModel(actualModel) : "—"}</p>
      )}
    </div>
  );
}

/** Dòng cảnh báo dưới câu trả lời trong khung chat. */
export function FallbackLine({ calls, preferredModel, actualModel, renderModel = plain }: Props) {
  const chain = attemptChain(calls);
  const failed = chain?.find((step) => !step.ok);
  return (
    <p role="status" className="text-xs text-[var(--muted)]">
      {tr("Model ưu tiên ", "The preferred model ")}
      <strong>{preferredModel ? renderModel(preferredModel) : "—"}</strong>
      {failed ? tr(` không dùng được (${failed.outcome}). `, ` was unavailable (${failed.outcome}). `) : tr(" không dùng được. ", " was unavailable. ")}
      {tr("Câu trả lời này đến từ ", "This answer came from ")}
      <strong>{actualModel ? renderModel(actualModel) : "—"}</strong>.
    </p>
  );
}
