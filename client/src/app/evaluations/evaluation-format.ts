import { EvaluationHttpError, type EvaluationStrategy } from "@/lib/evaluations";
import { tr } from "@/lib/i18n";

export const strategyName: Record<EvaluationStrategy, string> = {
  fixed_model: "Fixed Model",
  intelligent_router: "Intelligent Routing",
};

export const kindName = { benchmark: "Benchmark", regression: "Regression" } as const;

export function errorMessage(error: unknown) {
  return error instanceof EvaluationHttpError ? error.message : tr("Không kết nối được API Evaluation. Hãy thử lại.", "Could not reach the Evaluation API. Please try again.");
}

export const outcomeName = {
  get success() { return tr("Thành công", "Success"); }, get error() { return tr("Lỗi", "Error"); }, timeout: "Timeout", get cancelled() { return tr("Đã hủy", "Cancelled"); },
};

const quality = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 3 });
export function formatQuality(value: number | string | null) {
  return value === null ? "N/A" : quality.format(Number(value));
}
