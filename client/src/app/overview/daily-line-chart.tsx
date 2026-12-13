import { useEffect, useRef, useState } from "react";
import styles from "../_observability/dashboard.module.css";
import { tr } from "@/lib/i18n";

export type DailyPoint = {
  date: string;
  amount: number | null;
  display: string;
  coverage?: string;
};

const plotInset = 12;
const dayMs = 86_400_000;

function axisMaximum(rows: DailyPoint[], unitMinimum: number) {
  const max = rows.reduce((result, row) => Math.max(result, row.amount ?? 0), unitMinimum);
  if (max === 0 || max === 1) return 1;
  const interval = max / 4;
  const magnitude = 10 ** Math.floor(Math.log10(interval));
  return 4 * Math.ceil(interval / magnitude) * magnitude;
}

function axisPositions(rows: DailyPoint[]) {
  const times = rows.map((row) => Date.parse(row.date));
  const first = times[0];
  const last = times[times.length - 1];
  return times.map((time) => first === last ? 0.5 : (time - first) / (last - first));
}

function drawChart(
  canvas: HTMLCanvasElement, rows: DailyPoint[], positions: number[], maximum: number, active: number,
) {
  const context = canvas.getContext("2d");
  const { width, height } = canvas.getBoundingClientRect();
  if (!context || width <= 2 * plotInset || height <= 2 * plotInset) return;
  const resolution = Math.min(window.devicePixelRatio || 1, 2);
  canvas.width = Math.round(width * resolution);
  canvas.height = Math.round(height * resolution);
  context.scale(resolution, resolution);

  const variables = getComputedStyle(canvas);
  const accent = variables.getPropertyValue("--brand").trim() || variables.getPropertyValue("--accent").trim();
  const line = variables.getPropertyValue("--line").trim();
  const bottom = height - plotInset;
  const plotWidth = width - 2 * plotInset;
  const plotHeight = height - 2 * plotInset;
  const x = (index: number) => plotInset + positions[index] * plotWidth;
  const y = (amount: number) => bottom - amount / maximum * plotHeight;

  context.strokeStyle = line;
  for (let tick = 0; tick <= 4; tick += 1) {
    const row = plotInset + plotHeight * tick / 4;
    context.beginPath();
    context.moveTo(plotInset, row);
    context.lineTo(width - plotInset, row);
    context.stroke();
  }

  context.strokeStyle = accent;
  context.fillStyle = accent;
  context.lineWidth = 2;
  for (let index = 1; index < rows.length; index += 1) {
    const previous = rows[index - 1];
    const current = rows[index];
    if (previous.amount === null || current.amount === null
      || Date.parse(current.date) - Date.parse(previous.date) !== dayMs) continue;

    const startX = x(index - 1);
    const startY = y(previous.amount);
    const endX = x(index);
    const endY = y(current.amount);
    context.beginPath();
    context.moveTo(startX, startY);
    context.lineTo(endX, endY);
    context.stroke();
    context.lineTo(endX, bottom);
    context.lineTo(startX, bottom);
    context.globalAlpha = 0.10;
    context.fill();
    context.globalAlpha = 1;
  }

  if (active >= 0) {
    context.strokeStyle = accent;
    context.setLineDash([3, 4]);
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(x(active), plotInset);
    context.lineTo(x(active), bottom);
    context.stroke();
    context.setLineDash([]);
  }
  rows.forEach(({ amount }, index) => {
    if (amount === null) return;
    context.beginPath();
    context.arc(x(index), y(amount), index === active ? 4.5 : 3, 0, 2 * Math.PI);
    context.fill();
  });
}

export function DailyLineChart({
  rows, label, formatAxis, unitMinimum,
}: {
  rows: DailyPoint[];
  label: string;
  formatAxis: (value: number) => string;
  unitMinimum: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [selectedDate, setSelectedDate] = useState<string>();
  const activeDateIndex = rows.findIndex(({ date }) => date === selectedDate);
  const active = activeDateIndex < 0 ? rows.length - 1 : activeDateIndex;
  const point = rows[active];
  const maximum = axisMaximum(rows, unitMinimum);
  const positions = axisPositions(rows);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const render = () => drawChart(canvas, rows, positions, maximum, active);
    render();
    const size = new ResizeObserver(render);
    size.observe(canvas);
    const theme = new MutationObserver(render);
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => {
      size.disconnect();
      theme.disconnect();
    };
  }, [rows, positions, maximum, active]);

  if (!point) return <p className={styles.empty}>{tr("Không có request trong khoảng đã chọn.", "No requests in the selected range.")}</p>;

  const tickLabels = Array.from({ length: 5 }, (_, index) => formatAxis(maximum * (4 - index) / 4));
  const middle = Math.round((rows.length - 1) / 2);
  const dateTicks = [...new Set([0, middle, rows.length - 1])]
    .filter((index) => index === 0 || index === rows.length - 1 || (positions[index] >= 0.23 && positions[index] <= 0.77));

  return (
    <div className={styles.trend}>
      <p className={styles.trendReading} aria-live="polite">
        <time dateTime={point.date}>{point.date}</time>
        <strong>{point.display}</strong>
        {point.coverage && <span>{point.coverage}</span>}
      </p>
      <div className={styles.trendGrid}>
        <div className={styles.trendAxis} aria-hidden="true">
          {tickLabels.map((tick, index) => <span key={index}>{tick}</span>)}
        </div>
        <div
          className={styles.trendPlot} tabIndex={0} role="group"
          aria-label={tr(`${label} theo ngày UTC. Dùng phím mũi tên trái hoặc phải để xem từng ngày.`, `${label} by UTC day. Use the left or right arrow keys to step through days.`)}
          onKeyDown={(event) => {
            if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
            event.preventDefault();
            const index = Math.max(0, Math.min(rows.length - 1, active + (event.key === "ArrowLeft" ? -1 : 1)));
            setSelectedDate(rows[index].date);
          }}
          onPointerMove={(event) => {
            const rect = event.currentTarget.getBoundingClientRect();
            const relative = (event.clientX - rect.left - plotInset) / (rect.width - 2 * plotInset);
            const closest = positions.reduce((best, x, index) =>
              Math.abs(x - relative) < Math.abs(positions[best] - relative) ? index : best, 0);
            setSelectedDate(rows[closest].date);
          }}
        >
          <canvas ref={canvasRef} aria-hidden="true" />
        </div>
        <div className={styles.trendDates} aria-hidden="true">
          {dateTicks.map((index) => {
            const relative = positions[index] * 100;
            return (
              <time key={rows[index].date} dateTime={rows[index].date}
                style={{ left: `${relative}%`, transform: `translateX(-${relative}%)` }}>
                {rows[index].date}
              </time>
            );
          })}
        </div>
      </div>
      <details className={styles.trendDetails}>
        <summary>{tr("Xem bảng số liệu", "View data table")}</summary>
        <table className={styles.trendTable} aria-label={tr(`${label} theo ngày UTC`, `${label} by UTC day`)}>
          <thead><tr><th scope="col">{tr("Ngày UTC", "UTC day")}</th><th scope="col">{label}</th><th scope="col">{tr("Độ bao phủ", "Coverage")}</th></tr></thead>
          <tbody>{rows.map((row) => (
            <tr key={row.date}><th scope="row">{row.date}</th><td>{row.display}</td><td>{row.coverage ?? "—"}</td></tr>
          ))}</tbody>
        </table>
      </details>
    </div>
  );
}
