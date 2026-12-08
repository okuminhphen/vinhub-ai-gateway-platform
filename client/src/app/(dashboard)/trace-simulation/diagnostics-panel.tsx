"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { Card, EmptyState, PaginationBar, StatusBadge, btnGhost, btnPrimary } from "@/components/ui";
import { tr } from "@/lib/i18n";
import { requestTraceHref } from "@/lib/observability";
import type {
  FailureHotspot,
  FailureStage,
  Severity,
  SimulationScenarioInput,
  TraceDiagnosticsResponse,
} from "@/lib/traceSimulation";

const STAGE_META: Record<FailureStage, { vi: string; en: string; step: string }> = {
  guardrail_safety: { step: "01", vi: "Guardrail & An toàn", en: "Guardrail & Safety" },
  router_jev: { step: "02", vi: "Smart Router (Jev)", en: "Smart Router (Jev)" },
  candidate_filter: { step: "03", vi: "Bộ lọc Ứng viên", en: "Candidate Filter" },
  provider_execution: { step: "04", vi: "Thực thi Provider", en: "Provider Execution" },
  fallback_budget: { step: "05", vi: "Fallback & Ngân sách", en: "Fallback & Budget" },
  degradation_drift: { step: "06", vi: "Suy thoái & Drift", en: "Degradation & Drift" },
};

const SEVERITY_TONE: Record<Severity, "red" | "amber" | "gray"> = {
  critical: "red",
  high: "red",
  medium: "amber",
  low: "gray",
};

function fmtUsd(raw: string) {
  const num = Number(raw);
  if (!Number.isFinite(num) || num === 0) return "$0";
  if (num < 0.01) return `$${num.toFixed(5)}`;
  return `$${num.toFixed(4)}`;
}

function fmtDriftValue(value: number | null, unit: string | null) {
  if (value == null) return "N/A";
  if (unit === "ratio") return `${(value * 100).toFixed(1)}%`;
  if (unit === "ms") return `${Math.round(value)} ms`;
  if (unit === "USD") return `$${value.toFixed(6)}`;
  return String(value);
}

export function DiagnosticsPanel({
  data,
  onSimulateFix,
}: {
  data: TraceDiagnosticsResponse;
  onSimulateFix: (scenario: SimulationScenarioInput) => void;
}) {
  const [selectedStage, setSelectedStage] = useState<FailureStage | "all">("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(5);
  const [expandedId, setExpandedId] = useState<string | null>(data.hotspots[0]?.hotspot_id ?? null);

  const visibleHotspots = useMemo(() => {
    const byStage =
      selectedStage === "all"
        ? data.hotspots
        : data.hotspots.filter((item) => item.stage === selectedStage);
    const q = search.trim().toLowerCase();
    if (!q) return byStage;
    return byStage.filter(
      (h) =>
        h.title.toLowerCase().includes(q) ||
        h.summary.toLowerCase().includes(q) ||
        (h.slice.model_id ?? "").toLowerCase().includes(q) ||
        (h.slice.error_code ?? "").toLowerCase().includes(q) ||
        h.evidence_trace_ids.some((id) => id.toLowerCase().includes(q)),
    );
  }, [data.hotspots, selectedStage, search]);

  const totalPages = Math.max(1, Math.ceil(visibleHotspots.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedHotspots = visibleHotspots.slice((safePage - 1) * pageSize, safePage * pageSize);

  return (
    <div className="space-y-4">
      {/* 6-Stage Pipeline Failure Map */}
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold">
              {tr("Bản đồ khoanh vùng điểm lỗi theo 6 tầng Pipeline", "6-Stage Pipeline Failure Localization Map")}
            </h2>
            <p className="text-xs text-[var(--muted)]">
              {tr(
                "Nhấn vào từng tầng để lọc các điểm lỗi (Hotspots) thuộc tầng đó.",
                "Click any pipeline stage to filter localized failure hotspots.",
              )}
            </p>
          </div>
          {selectedStage !== "all" && (
            <button
              type="button"
              className={btnGhost}
              onClick={() => {
                setSelectedStage("all");
                setPage(1);
              }}
            >
              {tr("Hiện tất cả 6 tầng", "Show all 6 stages")}
            </button>
          )}
        </div>

        <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-3">
          {data.stage_summaries.map((stage) => {
            const meta = STAGE_META[stage.stage];
            const active = selectedStage === stage.stage;
            const hasIssue = stage.hotspot_count > 0;
            return (
              <button
                key={stage.stage}
                type="button"
                onClick={() => {
                  setSelectedStage(active ? "all" : stage.stage);
                  setPage(1);
                }}
                className={`rounded-lg border p-3 text-left transition ${
                  active
                    ? "border-[var(--brand)] bg-[var(--brand-soft)]"
                    : hasIssue
                      ? "border-[var(--line)] bg-[var(--canvas)] hover:border-[var(--brand)]"
                      : "border-[var(--line)] bg-[var(--surface)] opacity-75 hover:opacity-100"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wide text-[var(--muted)]">
                    {tr("Tầng", "Stage")} {meta.step}
                  </span>
                  <StatusBadge tone={hasIssue ? "red" : "green"}>
                    {hasIssue
                      ? tr(`${stage.hotspot_count} điểm lỗi`, `${stage.hotspot_count} hotspots`)
                      : tr("Ổn định", "Healthy")}
                  </StatusBadge>
                </div>
                <p className="mt-1 text-sm font-semibold text-[var(--ink)]">{tr(meta.vi, meta.en)}</p>
                <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
                  <span>
                    {stage.affected_requests} req ({(stage.share_of_requests * 100).toFixed(1)}%)
                  </span>
                  <span>
                    {tr("Lãng phí", "Wasted")}: {fmtUsd(stage.wasted_cost_usd)}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </Card>

      {/* Ranked Hotspots with Search, Inline Expandable Details & Pagination */}
      <Card className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold">
              {tr("Điểm lỗi & Suy thoái đã phát hiện", "Detected Failure Hotspots & Drift")} ({visibleHotspots.length})
            </h2>
            <p className="text-xs text-[var(--muted)]">
              {tr(
                "Xếp hạng theo Impact Score · Bấm vào từng hàng để xổ chi tiết lát cắt, bằng chứng Trace ID và phương án sửa.",
                "Ranked by Impact Score · Click any hotspot row to expand localized slice, evidence trace IDs, and fix.",
              )}
            </p>
          </div>
          <input
            type="search"
            className="w-full max-w-xs rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-3 py-1.5 text-xs text-[var(--ink)]"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder={tr("Tìm theo model, mã lỗi, trace ID…", "Search model, error code, trace ID…")}
            aria-label={tr("Tìm điểm lỗi", "Search failure hotspots")}
          />
        </div>

        {pagedHotspots.length === 0 ? (
          <EmptyState>
            {tr(
              "Không phát hiện điểm lỗi hoặc suy thoái nào khớp bộ lọc hiện tại.",
              "No failure hotspots or performance drift match the current filter.",
            )}
          </EmptyState>
        ) : (
          <div className="divide-y divide-[var(--line)] overflow-hidden rounded-lg border border-[var(--line)]">
            {pagedHotspots.map((hotspot: FailureHotspot) => {
              const stageMeta = STAGE_META[hotspot.stage];
              const isOpen = expandedId === hotspot.hotspot_id;
              return (
                <article key={hotspot.hotspot_id} className="bg-[var(--surface)]">
                  <div
                    role="button"
                    tabIndex={0}
                    aria-expanded={isOpen}
                    onClick={() => setExpandedId(isOpen ? null : hotspot.hotspot_id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setExpandedId(isOpen ? null : hotspot.hotspot_id);
                      }
                    }}
                    className={`flex flex-wrap items-center justify-between gap-3 px-4 py-3 transition hover:bg-[var(--soft)] cursor-pointer ${
                      isOpen ? "bg-[var(--brand-soft)]" : ""
                    }`}
                  >
                    <div className="flex min-w-0 flex-1 items-start gap-2.5">
                      <span aria-hidden="true" className="mt-0.5 text-xs text-[var(--muted)]">
                        {isOpen ? "▾" : "▸"}
                      </span>
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <StatusBadge tone={SEVERITY_TONE[hotspot.severity]}>
                            {hotspot.severity.toUpperCase()}
                          </StatusBadge>
                          <span className="rounded bg-[var(--canvas)] px-2 py-0.5 text-xs font-medium text-[var(--muted)]">
                            {stageMeta.step} · {tr(stageMeta.vi, stageMeta.en)}
                          </span>
                          <span className="text-xs text-[var(--muted)]">
                            Impact: <strong className="text-[var(--ink)]">{hotspot.impact_score.toFixed(1)}</strong>
                          </span>
                        </div>
                        <h3 className="text-sm font-semibold text-[var(--ink)]">{hotspot.title}</h3>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-3 text-right text-xs text-[var(--muted)]">
                      <div>
                        <div className="font-semibold text-[var(--ink)]">
                          {hotspot.affected_requests} {tr("request", "req")} ({(hotspot.share_of_requests * 100).toFixed(1)}%)
                        </div>
                        {Number(hotspot.wasted_cost_usd) > 0 && (
                          <div className="text-[var(--error)]">{fmtUsd(hotspot.wasted_cost_usd)}</div>
                        )}
                      </div>
                      {hotspot.suggested_fix?.simulation_scenario && (
                        <button
                          type="button"
                          className={btnPrimary}
                          onClick={(e) => {
                            e.stopPropagation();
                            onSimulateFix(hotspot.suggested_fix!.simulation_scenario!);
                          }}
                        >
                          {tr("Kiểm chứng trong Simulator", "Verify in Simulator")}
                        </button>
                      )}
                    </div>
                  </div>

                  {/* Inline Expandable Details Drawer directly below this row */}
                  {isOpen && (
                    <div className="space-y-3 border-t border-[var(--line)] border-l-2 border-l-[var(--brand)] bg-[var(--canvas)] px-4 py-3.5">
                      <p className="text-xs text-[var(--muted)]">{hotspot.summary}</p>

                      {/* Localized Slice Metadata */}
                      <div className="flex flex-wrap items-center gap-2 text-xs">
                        {hotspot.slice.application_id && (
                          <span className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5">
                            App: <ApplicationName id={hotspot.slice.application_id} />
                          </span>
                        )}
                        {hotspot.slice.model_id && (
                          <span className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5">
                            Model: <ModelName id={hotspot.slice.model_id} />
                          </span>
                        )}
                        {hotspot.slice.provider_id && (
                          <span className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5">
                            Provider: <code>{hotspot.slice.provider_id}</code>
                          </span>
                        )}
                        {hotspot.slice.error_code && (
                          <span className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5">
                            Code: <code>{hotspot.slice.error_code}</code>
                          </span>
                        )}
                        {hotspot.wasted_latency_ms > 0 && (
                          <span className="rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5">
                            {tr("Độ trễ lãng phí", "Wasted latency")}: {hotspot.wasted_latency_ms.toLocaleString()} ms
                          </span>
                        )}
                        {hotspot.baseline_value != null && hotspot.current_value != null && (
                          <span className="rounded-md border border-[var(--warning)] bg-[var(--warning-bg)] px-2 py-0.5 text-[var(--warning)]">
                            Baseline {fmtDriftValue(hotspot.baseline_value, hotspot.metric_unit)} → Current{" "}
                            {fmtDriftValue(hotspot.current_value, hotspot.metric_unit)}
                          </span>
                        )}
                      </div>

                      {/* Evidence Trace Links */}
                      {hotspot.evidence_trace_ids.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5 text-xs">
                          <span className="font-medium text-[var(--muted)]">
                            {tr("Bằng chứng trace:", "Evidence traces:")}
                          </span>
                          {hotspot.evidence_trace_ids.map((traceId) => (
                            <Link
                              key={traceId}
                              href={requestTraceHref(traceId, {
                                application_id: hotspot.slice.application_id ?? undefined,
                              })}
                              className="rounded border border-[var(--line)] bg-[var(--surface)] px-2 py-0.5 font-mono text-[11px] text-[var(--brand)] hover:underline"
                            >
                              {traceId}
                            </Link>
                          ))}
                        </div>
                      )}

                      {hotspot.suggested_fix && (
                        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-2 text-xs">
                          <div>
                            <span className="font-semibold text-[var(--ink)]">{hotspot.suggested_fix.label}</span>
                            <span className="text-[var(--muted)]"> — {hotspot.suggested_fix.rationale}</span>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </article>
              );
            })}
          </div>
        )}

        <PaginationBar
          page={safePage}
          pageSize={pageSize}
          total={visibleHotspots.length}
          onPageChange={setPage}
          onPageSizeChange={setPageSize}
          pageSizeOptions={[5, 10, 20]}
        />
      </Card>
    </div>
  );
}
