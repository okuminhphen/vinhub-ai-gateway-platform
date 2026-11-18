export const integer = new Intl.NumberFormat("vi-VN");
export const decimals = new Intl.NumberFormat("vi-VN", { maximumFractionDigits: 2 });
const dollars = new Intl.NumberFormat("vi-VN", {
  style: "currency", currency: "USD", maximumFractionDigits: 8,
});
const percentage = new Intl.NumberFormat("vi-VN", { style: "percent", maximumFractionDigits: 1 });
export const utcTime = new Intl.DateTimeFormat("vi-VN", {
  day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
  hourCycle: "h23", timeZone: "UTC",
});

export const formatCost = (value: string | null) => value === null ? "N/A" : dollars.format(Number(value));
export const formatLatency = (value: number | null) => value === null ? "N/A" : `${decimals.format(value)} ms`;
export const formatRate = (value: number | null) => value === null ? "N/A" : percentage.format(value);
export const requestStatus = { success: "Thành công", error: "Lỗi", cancelled: "Đã hủy" } as const;
