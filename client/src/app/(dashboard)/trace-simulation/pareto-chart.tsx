"use client";

import type { ParetoQualityAxis, SimulatedParetoPoint } from "@/lib/traceSimulation";
import { tr } from "@/lib/i18n";
import { Card } from "@/components/ui";

type PlotPoint = {
  point: SimulatedParetoPoint;
  cost: number;
  quality: number;
  p95: number;
};

function qualityOf(point: SimulatedParetoPoint, axis: ParetoQualityAxis): number | null {
  if (axis === "f05_quality_score") return point.metrics.quality_score;
  if (axis === "expected_suitability") return point.metrics.expected_suitability;
  return null;
}

function fmtUsd(value: number) {
  if (value === 0) return "$0";
  if (value < 0.01) return `$${value.toFixed(5)}`;
  return `$${value.toFixed(4)}`;
}

export function ParetoChart({
  points,
  qualityAxis,
  selectedId,
  onSelect,
}: {
  points: SimulatedParetoPoint[];
  qualityAxis: ParetoQualityAxis;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const plotted: PlotPoint[] = points
    .map((point) => {
      const cost = point.metrics.total_cost_usd != null ? Number(point.metrics.total_cost_usd) : null;
      const quality = qualityOf(point, qualityAxis);
      const p95 = point.metrics.p95_latency_ms;
      if (cost == null || Number.isNaN(cost) || quality == null || p95 == null) return null;
      return { point, cost, quality, p95 };
    })
    .filter((item): item is PlotPoint => item !== null);

  if (plotted.length === 0) {
    return (
      <Card>
        <p className="text-sm text-[var(--muted)]">
          {tr(
            "Chưa đủ số đo chi phí, độ trễ và chất lượng/suitability để vẽ đường biên Pareto.",
            "Not enough cost, latency, and quality/suitability data to render the Pareto frontier.",
          )}
        </p>
      </Card>
    );
  }

  const width = 680;
  const height = 300;
  const padL = 68;
  const padR = 26;
  const padT = 22;
  const padB = 44;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const costs = plotted.map((p) => p.cost);
  const quals = plotted.map((p) => p.quality);
  const p95s = plotted.map((p) => p.p95);

  const minC = Math.min(...costs);
  const maxC = Math.max(...costs);
  const spanC = maxC - minC || Math.max(maxC * 0.2, 0.001);
  const c0 = Math.max(0, minC - spanC * 0.08);
  const c1 = maxC + spanC * 0.1;

  const minQ = Math.min(...quals);
  const maxQ = Math.max(...quals);
  const spanQ = maxQ - minQ || 0.1;
  const q0 = Math.max(0, minQ - spanQ * 0.15);
  const q1 = Math.min(1, maxQ + spanQ * 0.15);

  const minP95 = Math.min(...p95s);
  const maxP95 = Math.max(...p95s);
  const spanP95 = maxP95 - minP95 || 1;

  const xOf = (c: number) => padL + ((c - c0) / (c1 - c0 || 1)) * plotW;
  const yOf = (q: number) => padT + plotH - ((q - q0) / (q1 - q0 || 1)) * plotH;
  const rOf = (p95: number) => 6 + ((p95 - minP95) / spanP95) * 6;

  const frontierSorted = plotted
    .filter((item) => item.point.status === "frontier")
    .sort((a, b) => a.cost - b.cost || b.quality - a.quality);

  const frontierPath =
    frontierSorted.length >= 2
      ? frontierSorted.map((item, i) => `${i === 0 ? "M" : "L"} ${xOf(item.cost).toFixed(1)} ${yOf(item.quality).toFixed(1)}`).join(" ")
      : "";

  const xTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => c0 + t * (c1 - c0));
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => q0 + t * (q1 - q0));

  const yLabel =
    qualityAxis === "f05_quality_score"
      ? tr("Chất lượng F05 (%)", "F05 Quality (%)")
      : tr("Xác suất của router (%)", "Router probability (%)");

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold">
            {tr("Đường biên Pareto: Chi phí × Chất lượng × P95 Latency", "Pareto Frontier: Cost × Quality × P95 Latency")}
          </h2>
          <p className="text-xs text-[var(--muted)]">
            {tr(
              "Góc trên-trái tốt nhất (rẻ hơn, chất lượng cao hơn). Kích thước chấm biểu thị P95 latency (chấm nhỏ = nhanh hơn).",
              "Top-left is optimal (cheaper, higher quality). Circle size reflects P95 latency (smaller = faster).",
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs text-[var(--muted)]">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[var(--success)]" />
            {tr("Trên biên Pareto", "Pareto frontier")}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[var(--brand)]" />
            {tr("Baseline hiện tại", "Observed baseline")}
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[var(--muted)] opacity-60" />
            {tr("Bị trội", "Dominated")}
          </span>
        </div>
      </div>

      <div className="overflow-x-auto">
        <svg
          viewBox={`0 0 ${width} ${height}`}
          className="h-auto w-full min-w-[520px] select-none"
          role="img"
          aria-label={tr("Biểu đồ biên Pareto Chi phí và Chất lượng", "Cost vs Quality Pareto frontier scatter plot")}
        >
          {/* Grid lines */}
          {yTicks.map((val, idx) => {
            const y = yOf(val);
            return (
              <g key={`y-${idx}`}>
                <line x1={padL} y1={y} x2={width - padR} y2={y} stroke="var(--line)" strokeDasharray="3 3" />
                <text x={padL - 8} y={y + 4} textAnchor="end" fontSize="11" fill="var(--muted)">
                  {(val * 100).toFixed(0)}%
                </text>
              </g>
            );
          })}
          {xTicks.map((val, idx) => {
            const x = xOf(val);
            return (
              <g key={`x-${idx}`}>
                <line x1={x} y1={padT} x2={x} y2={height - padB} stroke="var(--line)" strokeDasharray="3 3" />
                <text x={x} y={height - padB + 16} textAnchor="middle" fontSize="11" fill="var(--muted)">
                  {fmtUsd(val)}
                </text>
              </g>
            );
          })}

          {/* Axes */}
          <line x1={padL} y1={padT} x2={padL} y2={height - padB} stroke="var(--field-border)" />
          <line x1={padL} y1={height - padB} x2={width - padR} y2={height - padB} stroke="var(--field-border)" />

          {/* Axis labels */}
          <text x={padL + plotW / 2} y={height - 6} textAnchor="middle" fontSize="11" fontWeight="600" fill="var(--muted)">
            {tr("Tổng chi phí ước tính (USD) — thấp hơn tốt hơn", "Total estimated cost (USD) — lower is better")}
          </text>
          <text
            x={14}
            y={padT + plotH / 2}
            textAnchor="middle"
            fontSize="11"
            fontWeight="600"
            fill="var(--muted)"
            transform={`rotate(-90 14 ${padT + plotH / 2})`}
          >
            {yLabel}
          </text>

          {/* Pareto frontier polyline */}
          {frontierPath && (
            <path
              d={frontierPath}
              fill="none"
              stroke="var(--success)"
              strokeWidth="2"
              strokeDasharray="5 3"
              opacity="0.75"
            />
          )}

          {/* Scenario circles */}
          {(() => {
            const placedLabels: { x: number; y: number }[] = [];
            return plotted.map(({ point, cost, quality, p95 }) => {
              const cx = xOf(cost);
              const cy = yOf(quality);
              const r = rOf(p95);
              const isSelected = point.scenario_id === selectedId;
              const fill = point.is_baseline
                ? "var(--brand)"
                : point.status === "frontier"
                  ? "var(--success)"
                  : "var(--muted)";
              const showLabel = point.status === "frontier" || point.is_baseline || isSelected;
              const flipLeft = cx > width - padR - 155;
              const labelX = flipLeft ? cx - r - 6 : cx + r + 6;
              let labelY = cy + 3;
              if (showLabel) {
                for (const prev of placedLabels) {
                  if (Math.abs(prev.x - labelX) < 120 && Math.abs(prev.y - labelY) < 13) {
                    labelY += labelY > padT + plotH - 20 ? -13 : 13;
                  }
                }
                placedLabels.push({ x: labelX, y: labelY });
              }
              return (
                <g
                  key={point.scenario_id}
                  className="cursor-pointer"
                  onClick={() => onSelect(point.scenario_id)}
                >
                  <circle
                    cx={cx}
                    cy={cy}
                    r={isSelected ? r + 3 : r}
                    fill={fill}
                    fillOpacity={point.status === "dominated" && !point.is_baseline ? 0.55 : 0.88}
                    stroke={isSelected ? "var(--ink)" : "var(--surface)"}
                    strokeWidth={isSelected ? 2.5 : 1.5}
                  >
                    <title>{`${point.name}\nCost: ${fmtUsd(cost)} · Quality: ${(quality * 100).toFixed(1)}% · P95: ${p95} ms`}</title>
                  </circle>
                  {showLabel && (
                    <text
                      x={labelX}
                      y={labelY}
                      textAnchor={flipLeft ? "end" : "start"}
                      fontSize="10.5"
                      fontWeight={isSelected ? "700" : "500"}
                      fill="var(--ink)"
                    >
                      {point.name.length > 26 ? `${point.name.slice(0, 24)}…` : point.name}
                    </text>
                  )}
                </g>
              );
            });
          })()}
        </svg>
      </div>
    </Card>
  );
}
