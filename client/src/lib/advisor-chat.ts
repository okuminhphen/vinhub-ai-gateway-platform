import type { ChatOutcome } from "./policy-optimization";

const badges: Partial<Record<ChatOutcome, { label: string; tone: "gray" | "amber" | "red" }>> = {
  no_signal: { label: "Chưa đủ bằng chứng", tone: "gray" },
  blocked: { label: "Đang vướng điều kiện", tone: "amber" },
  no_tool: { label: "Chưa đọc được dữ liệu", tone: "red" },
  tool_error: { label: "Lỗi công cụ", tone: "red" },
  model_unavailable: { label: "Model không khả dụng", tone: "red" },
};

export function chatOutcomeBadge(outcome: ChatOutcome | null | undefined) {
  return outcome ? badges[outcome] : undefined;
}
