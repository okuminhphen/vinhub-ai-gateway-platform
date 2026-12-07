import type { ChatOutcome } from "./policy-optimization";

// `label` là tiếng Việt (giữ nguyên cho test và nơi dùng cũ); `labelEn` là bản tiếng Anh để giao diện chọn theo ngôn ngữ.
const badges: Partial<Record<ChatOutcome, { label: string; labelEn: string; tone: "gray" | "amber" | "red" }>> = {
  no_signal: { label: "Chưa đủ bằng chứng", labelEn: "Not enough evidence", tone: "gray" },
  blocked: { label: "Đang vướng điều kiện", labelEn: "Blocked by a condition", tone: "amber" },
  no_tool: { label: "Chưa đọc được dữ liệu", labelEn: "Could not read the data", tone: "red" },
  tool_error: { label: "Lỗi công cụ", labelEn: "Tool error", tone: "red" },
  model_unavailable: { label: "Model không khả dụng", labelEn: "Model unavailable", tone: "red" },
};

export function chatOutcomeBadge(outcome: ChatOutcome | null | undefined) {
  return outcome ? badges[outcome] : undefined;
}
