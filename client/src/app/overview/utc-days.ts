const dayMs = 86_400_000;
const isoDay = (value: number) => new Date(value).toISOString().slice(0, 10);

export function parseUtcDay(value: string | null) {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return "";
  const instant = Date.parse(value);
  return Number.isFinite(instant) && isoDay(instant) === value ? value : "";
}

export function overviewDates(from: string, to: string, now = new Date()) {
  if (from || to) return { from, to };
  const today = Date.parse(isoDay(now.getTime()));
  return { from: isoDay(today - 6 * dayMs), to: isoDay(today + dayMs) };
}

export function chartDates(from: string, to: string, observed: string[]) {
  const start = Date.parse(from);
  const count = (Date.parse(to) - start) / dayMs;
  // Keep a complete axis for short windows and avoid allocating a row per day for legacy open ranges.
  if (!(count > 0 && count <= 31)) return observed;
  return Array.from({ length: count }, (_, index) => isoDay(start + index * dayMs));
}
