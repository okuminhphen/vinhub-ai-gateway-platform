import type { EvaluationRunView, EvaluationStrategy, GateStatus } from "@/lib/evaluations";

export const strategyName: Record<EvaluationStrategy, string> = {
  fixed_model: "Fixed Model",
  intelligent_router: "Intelligent Routing",
};

export const runStatus: Record<EvaluationRunView["status"], string> = {
  pending: "Đang xếp hàng",
  running: "Đang chạy",
  completed: "Hoàn tất",
  failed: "Lượt chạy lỗi",
};

export const gateStatus: Record<GateStatus, string> = {
  pass: "Đạt",
  fail: "Không đạt",
  insufficient_data: "Thiếu dữ liệu",
};

export const outcomeName = {
  success: "Thành công", error: "Lỗi", timeout: "Timeout", cancelled: "Đã hủy",
};

const quality = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 3 });
export function formatQuality(value: number | string | null) {
  return value === null ? "N/A" : quality.format(Number(value));
}
