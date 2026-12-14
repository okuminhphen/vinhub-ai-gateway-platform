import { tr } from "../../lib/i18n";
export const integer = new Intl.NumberFormat("vi-VN");
export const decimals = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const dollars = (amount: number) => new Intl.NumberFormat(tr("vi-VN", "en-US"), {
  style: "currency", currency: "USD", currencyDisplay: "code", maximumFractionDigits: 8,
}).format(amount);
const percentage = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 1 });
export const utcTime = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  hourCycle: "h23", timeZone: "UTC",
});

export const formatCost = (value: string | null) => value === null ? "N/A" : dollars(Number(value));
export const formatLatency = (value: number | null) => value === null ? "N/A" : value >= 1000
  ? `${(value / 1000).toLocaleString(tr("vi-VN", "en-US"), { maximumFractionDigits: 1 })} s`
  : `${value.toLocaleString(tr("vi-VN", "en-US"), { maximumFractionDigits: 2 })} ms`;
export const formatRate = (value: number | null) => value === null ? "N/A" : percentage.format(value);
export const requestStatus = {
  get success() { return tr("Thành công", "Success"); },
  get error() { return tr("Lỗi", "Error"); },
  get cancelled() { return tr("Đã hủy", "Cancelled"); },
};

/** Lời so chi phí routing với mốc "luôn dùng một model". Thiếu một vế thì N/A, không coi là 0. */
export function costDifference(actual: string | null, estimate: string | null) {
  if (actual === null || estimate === null) return "N/A";
  const delta = Number(estimate) - Number(actual);
  if (Math.abs(delta) < 5e-9) return tr("Bằng nhau", "Equal");
  const share = Number(estimate) > 0 ? ` (${percentage.format(Math.abs(delta) / Number(estimate))})` : "";
  return tr(`Routing ${delta > 0 ? "rẻ hơn" : "đắt hơn"} ${dollars(Math.abs(delta))}${share}`, `Routing ${delta > 0 ? "saves" : "costs"} ${dollars(Math.abs(delta))}${delta > 0 ? "" : " more"}${share}`);
}

