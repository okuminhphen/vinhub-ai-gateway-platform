import type { EvaluationRunView, EvaluationStrategy, GateStatus } from "@/lib/evaluations";
import { tr } from "@/lib/i18n";

export const strategyName: Record<EvaluationStrategy, string> = {
  fixed_model: "Fixed Model",
  intelligent_router: "Intelligent Routing",
};

export const runStatus: Record<EvaluationRunView["status"], string> = {
  get pending() { return tr("Đang xếp hàng", "Queued"); },
  get running() { return tr("Đang chạy", "Running"); },
  get completed() { return tr("Hoàn tất", "Completed"); },
  get failed() { return tr("Lượt chạy lỗi", "Run failed"); },
};

export const gateStatus: Record<GateStatus, string> = {
  get pass() { return tr("Đạt", "Passed"); },
  get fail() { return tr("Không đạt", "Failed"); },
  get insufficient_data() { return tr("Thiếu dữ liệu", "Insufficient data"); },
};

export const outcomeName = {
  get success() { return tr("Thành công", "Success"); }, get error() { return tr("Lỗi", "Error"); }, timeout: "Timeout", get cancelled() { return tr("Đã hủy", "Cancelled"); },
};

const quality = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 3 });
export function formatQuality(value: number | string | null) {
  return value === null ? "N/A" : quality.format(Number(value));
}
