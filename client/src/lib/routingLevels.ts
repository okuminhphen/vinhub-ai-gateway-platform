import { tr } from "./i18n";

/** Năm mức độ của router IRT, từ rẻ nhất đến chắc nhất. */
export type RoutingLevel = "sieu_tiet_kiem" | "tiet_kiem" | "can_bang" | "dam_bao" | "dam_bao_cao";
export const ROUTING_LEVELS: readonly RoutingLevel[] = ["sieu_tiet_kiem", "tiet_kiem", "can_bang", "dam_bao", "dam_bao_cao"];

const LABELS: Record<RoutingLevel, [string, string]> = {
  sieu_tiet_kiem: ["Siêu tiết kiệm", "Super saver"],
  tiet_kiem: ["Tiết kiệm", "Saver"],
  can_bang: ["Cân bằng", "Balanced"],
  dam_bao: ["Đảm bảo", "Assured"],
  dam_bao_cao: ["Đảm bảo cao", "High assurance"],
};

/** Tên hiển thị của mức độ; mã lạ giữ nguyên. */
export function levelLabel(level: string): string {
  const row = LABELS[level as RoutingLevel];
  return row ? tr(row[0], row[1]) : level;
}
