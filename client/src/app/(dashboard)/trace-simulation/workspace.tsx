"use client";

import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState, type FormEvent } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ApplicationName, ModelName, useDisplayNames } from "@/components/DisplayNames";
import { queryKeys } from "@/components/QueryProvider";
import {
  Card,
  DataTable,
  EmptyState,
  ErrorNote,
  Modal,
  PageHeader,
  SegmentTabs,
  StatusBadge,
  btnGhost,
  btnPrimary,
  input,
  type Column,
} from "@/components/ui";
import { useReadableApps } from "@/app/_observability/use-readable-apps";
import { ApiClientError } from "@/lib/f02Api";
import type { PolicyVersion } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import {
  traceSimulationApi,
  type ParetoExclusion,
  type SimulatedParetoPoint,
  type SimulationScenarioInput,
} from "@/lib/traceSimulation";
import { DiagnosticsPanel } from "./diagnostics-panel";
import { ParetoChart } from "./pareto-chart";
import { ScenarioBuilder } from "./scenario-builder";

type ActiveTab = "simulation" | "diagnostics";
type WindowOption = "24h" | "7d" | "14d" | "30d";

const WINDOW_HOURS: Record<WindowOption, number> = {
  "24h": 24,
  "7d": 24 * 7,
  "14d": 24 * 14,
  "30d": 24 * 30,
};

function fmtCost(value: string | null) {
  if (value == null) return "N/A";
  const num = Number(value);
  if (!Number.isFinite(num)) return "N/A";
  if (num === 0) return "$0";
  if (num < 0.01) return `$${num.toFixed(5)}`;
  return `$${num.toFixed(4)}`;
}

function fmtPct(value: number | null) {
  if (value == null) return "N/A";
  return `${(value * 100).toFixed(1)}%`;
}

function fmtDeltaPct(value: number | null) {
  if (value == null) return "";
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(1)}%`;
}

function exclusionText(code: ParetoExclusion) {
  if (code === "MISSING_METRIC") return tr("Thiếu số đo", "Missing metric");
  if (code === "INCOMPLETE_COVERAGE") return tr("Độ phủ < 80%", "Coverage < 80%");
  return tr("Có request không định tuyến được", "Unroutable requests");
}

function buildWindow(windowOpt: WindowOption) {
  const end = new Date();
  const start = new Date(end.getTime() - WINDOW_HOURS[windowOpt] * 3600 * 1000);
  return { start: start.toISOString(), end: end.toISOString() };
}

export function TraceSimulationWorkspace() {
  const user = useSessionUser();
  const appIds = useReadableApps();
  const names = useDisplayNames();
  const queryClient = useQueryClient();
  const isAdmin = user?.role === "platform_admin";

  const [tab, setTab] = useState<ActiveTab>("simulation");
  const [appId, setAppId] = useState<string>("");
  const [windowOpt, setWindowOpt] = useState<WindowOption>("7d");
  const [customScenarios, setCustomScenarios] = useState<SimulationScenarioInput[]>([]);
  const [expandedScenarioId, setExpandedScenarioId] = useState<string | null>(null);
  const [scenarioSearch, setScenarioSearch] = useState("");

  // Admin Draft Creation Modal state
  const [draftTarget, setDraftTarget] = useState<SimulatedParetoPoint | null>(null);
  const [draftAppId, setDraftAppId] = useState("");
  const [draftName, setDraftName] = useState("");
  const [draftReason, setDraftReason] = useState("");
  const [createdDraft, setCreatedDraft] = useState<PolicyVersion | null>(null);

  const scenariosSignature = useMemo(() => JSON.stringify(customScenarios), [customScenarios]);

  const simQuery = useQuery({
    queryKey: queryKeys.traceSimulation({ appId: appId || "all", windowOpt, scenariosSignature }),
    queryFn: () => {
      const { start, end } = buildWindow(windowOpt);
      return traceSimulationApi.runSimulation({
        application_id: appId || null,
        start,
        end,
        include_default_presets: true,
        scenarios: customScenarios,
      });
    },
    placeholderData: keepPreviousData,
  });

  const diagQuery = useQuery({
    queryKey: queryKeys.traceDiagnostics({ appId: appId || "all", windowOpt }),
    queryFn: () => {
      const { start, end } = buildWindow(windowOpt);
      return traceSimulationApi.fetchDiagnostics({
        application_id: appId || null,
        from: start,
        to: end,
      });
    },
    placeholderData: keepPreviousData,
  });

  const createDraftMutation = useMutation({
    mutationFn: (vars: {
      applicationId: string;
      scenarioId: string;
      name: string;
      objective: NonNullable<SimulatedParetoPoint["objective"]>;
      blockedModelIds: string[];
      reason: string;
    }) =>
      traceSimulationApi.createDraftFromSimulation(vars.applicationId, {
        scenario_id: vars.scenarioId,
        name: vars.name,
        objective: vars.objective,
        blocked_model_ids: vars.blockedModelIds,
        reason: vars.reason,
      }),
    onSuccess: (created) => {
      setCreatedDraft(created);
      void queryClient.invalidateQueries({ queryKey: queryKeys.policies() });
    },
  });

  const simData = simQuery.data ?? null;
  const diagData = diagQuery.data ?? null;
  const isFetching = simQuery.isFetching || diagQuery.isFetching;
  const queryError = simQuery.error ?? diagQuery.error;
  const errorMessage = queryError
    ? queryError instanceof ApiClientError
      ? queryError.message
      : tr("Không tải được dữ liệu mô phỏng và chẩn đoán.", "Failed to load simulation and diagnostics data.")
    : "";

  function refreshAll() {
    void Promise.all([simQuery.refetch(), diagQuery.refetch()]);
  }

  function addCustomScenario(scenario: SimulationScenarioInput) {
    setCustomScenarios((prev) => [...prev.filter((s) => s.id !== scenario.id), scenario].slice(0, 12));
    setExpandedScenarioId(scenario.id);
    setTab("simulation");
  }

  function removeCustomScenario(id: string) {
    setCustomScenarios((prev) => prev.filter((s) => s.id !== id));
    if (expandedScenarioId === id) setExpandedScenarioId(null);
  }

  function openDraftModal(point: SimulatedParetoPoint) {
    const resolvedApp = appId || appIds[0] || "";
    setDraftTarget(point);
    setDraftAppId(resolvedApp);
    setDraftName(`Sim Draft · ${point.name}`.slice(0, 180));
    setDraftReason(
      tr(
        `Tạo từ mô phỏng Pareto (${point.scenario_id}): ${point.configuration}`,
        `Created from Pareto simulation (${point.scenario_id}): ${point.configuration}`,
      ),
    );
    createDraftMutation.reset();
    setCreatedDraft(null);
  }

  function submitDraft(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!draftTarget || !draftTarget.objective || !draftAppId) return;
    createDraftMutation.mutate({
      applicationId: draftAppId,
      scenarioId: draftTarget.scenario_id,
      name: draftName.trim(),
      objective: draftTarget.objective,
      blockedModelIds: draftTarget.blocked_model_ids,
      reason: draftReason.trim(),
    });
  }

  const frontierCount = useMemo(
    () => simData?.points.filter((p) => p.status === "frontier").length ?? 0,
    [simData],
  );

  const filteredPoints = useMemo(() => {
    const pts = simData?.points ?? [];
    const q = scenarioSearch.trim().toLowerCase();
    if (!q) return pts;
    return pts.filter(
      (pt) =>
        pt.name.toLowerCase().includes(q) ||
        pt.configuration.toLowerCase().includes(q) ||
        pt.status.toLowerCase().includes(q),
    );
  }, [simData, scenarioSearch]);

  const tableColumns = useMemo<Column<SimulatedParetoPoint>[]>(() => {
    const cols: Column<SimulatedParetoPoint>[] = [
      {
        header: tr("Kịch bản", "Scenario"),
        cell: (pt) => {
          const isOpen = expandedScenarioId === pt.scenario_id;
          return (
            <div className="flex items-start gap-2">
              <span
                aria-hidden="true"
                className="mt-0.5 inline-block w-3 text-xs text-[var(--muted)]"
              >
                {isOpen ? "▾" : "▸"}
              </span>
              <div>
                <div className="font-medium text-[var(--ink)]">{pt.name}</div>
                <div className="text-[11px] text-[var(--muted)]">
                  {pt.configuration} · <span className="uppercase">{pt.metrics.measurement_mode}</span>
                </div>
              </div>
            </div>
          );
        },
      },
      {
        header: tr("Chi phí (USD)", "Cost (USD)"),
        cell: (pt) => {
          const delta = pt.delta_vs_baseline;
          return (
            <div>
              <div className="font-medium">{fmtCost(pt.metrics.total_cost_usd)}</div>
              {delta?.cost_delta_pct != null && (
                <div className={`text-[11px] ${delta.cost_delta_pct <= 0 ? "text-[var(--success)]" : "text-[var(--error)]"}`}>
                  {fmtDeltaPct(delta.cost_delta_pct)}
                </div>
              )}
            </div>
          );
        },
      },
      {
        header: "P95 Latency",
        cell: (pt) => {
          const delta = pt.delta_vs_baseline;
          return (
            <div>
              <div className="font-medium">
                {pt.metrics.p95_latency_ms != null ? `${pt.metrics.p95_latency_ms} ms` : "N/A"}
              </div>
              {delta?.p95_latency_delta_ms != null && (
                <div className={`text-[11px] ${delta.p95_latency_delta_ms <= 0 ? "text-[var(--success)]" : "text-[var(--error)]"}`}>
                  {delta.p95_latency_delta_ms > 0 ? "+" : ""}
                  {delta.p95_latency_delta_ms} ms
                </div>
              )}
            </div>
          );
        },
      },
      {
        header: tr("Chất lượng F05", "F05 Quality"),
        cell: (pt) => (
          <div>
            <div>{fmtPct(pt.metrics.quality_score)}</div>
            <div className="text-[11px] text-[var(--muted)]">
              {pt.metrics.coverage.quality.available}/{pt.metrics.coverage.quality.total}
            </div>
          </div>
        ),
      },
      {
        header: tr("Xác suất của router", "Router probability"),
        cell: (pt) => (
          <div>
            <div>{fmtPct(pt.metrics.expected_suitability)}</div>
            <div className="text-[11px] text-[var(--muted)]">
              {pt.metrics.coverage.suitability.available}/{pt.metrics.coverage.suitability.total}
            </div>
          </div>
        ),
      },
      {
        header: tr("Rủi ro lỗi", "Error Risk"),
        cell: (pt) => (
          <div>
            <div>{fmtPct(pt.metrics.estimated_error_rate)}</div>
            {pt.metrics.no_route_count > 0 && (
              <div className="text-[11px] text-[var(--error)]">NO_ROUTE: {pt.metrics.no_route_count}</div>
            )}
          </div>
        ),
      },
      {
        header: tr("Biên Pareto", "Pareto"),
        cell: (pt) =>
          pt.status === "frontier" ? (
            <StatusBadge tone="green">{tr("Trên biên", "On frontier")}</StatusBadge>
          ) : pt.status === "dominated" ? (
            <div>
              <StatusBadge tone="gray">{tr("Bị trội", "Dominated")}</StatusBadge>
              <div className="mt-0.5 text-[11px] text-[var(--muted)]">
                {tr("bởi", "by")} {pt.dominated_by.slice(0, 2).join(", ")}
              </div>
            </div>
          ) : (
            <div>
              <StatusBadge tone="amber">{tr("Loại khỏi biên", "Excluded")}</StatusBadge>
              <div className="mt-0.5 text-[11px] text-[var(--muted)]">
                {pt.exclusions.map(exclusionText).join(" · ")}
              </div>
            </div>
          ),
      },
    ];

    if (isAdmin) {
      cols.push({
        header: tr("Thao tác", "Action"),
        cell: (pt) =>
          pt.kind === "smart_routing" && pt.objective ? (
            <button
              type="button"
              className={btnGhost}
              onClick={(e) => {
                e.stopPropagation();
                openDraftModal(pt);
              }}
            >
              {tr("Tạo Draft F03", "Create Draft")}
            </button>
          ) : (
            <span className="text-xs text-[var(--muted)]">—</span>
          ),
      });
    }
    return cols;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAdmin, expandedScenarioId]);

  const draftError = createDraftMutation.error
    ? createDraftMutation.error instanceof ApiClientError
      ? createDraftMutation.error.message
      : tr("Không thể tạo Draft Policy.", "Could not create Draft Policy.")
    : "";

  return (
    <div className="space-y-5">
      <PageHeader
        title={tr("Mô phỏng Trace & Khoanh vùng Điểm lỗi", "Trace Simulation & Failure Localization")}
        subtitle={tr(
          "Đánh giá định lượng (Chi phí – Chất lượng – Độ trễ) trên trace thực tế bằng 0 lượt gọi LLM và tự động phát hiện điểm lỗi theo 6 tầng pipeline.",
          "Quantitative Cost–Quality–Latency counterfactual simulation on real traces with zero LLM calls, plus 6-stage automated failure localization.",
        )}
      >
        <button type="button" className={btnPrimary} onClick={refreshAll} disabled={isFetching}>
          {isFetching ? tr("Đang phân tích…", "Analyzing…") : tr("Chạy lại phân tích", "Re-run analysis")}
        </button>
      </PageHeader>

      {/* Shared Context Filters */}
      <Card>
        <div className="flex flex-wrap items-end gap-3">
          <label className="grid min-w-[200px] flex-1 gap-1 text-xs font-medium text-[var(--muted)]">
            {tr("Phạm vi ứng dụng", "Application scope")}
            <select className={input} value={appId} onChange={(e) => setAppId(e.target.value)}>
              <option value="">
                {isAdmin ? tr("Toàn hệ thống", "All applications") : tr("Tất cả app được cấp quyền", "All authorized apps")}
              </option>
              {appIds.map((id) => (
                <option key={id} value={id}>
                  {names.app(id)}
                </option>
              ))}
            </select>
          </label>

          <label className="grid w-44 gap-1 text-xs font-medium text-[var(--muted)]">
            {tr("Cửa sổ thời gian", "Time window")}
            <select
              className={input}
              value={windowOpt}
              onChange={(e) => setWindowOpt(e.target.value as WindowOption)}
            >
              <option value="24h">{tr("24 giờ qua", "Last 24 hours")}</option>
              <option value="7d">{tr("7 ngày qua", "Last 7 days")}</option>
              <option value="14d">{tr("14 ngày qua", "Last 14 days")}</option>
              <option value="30d">{tr("30 ngày qua", "Last 30 days")}</option>
            </select>
          </label>

          {appId && (
            <div className="pb-2 text-xs text-[var(--muted)]">
              {tr("Đang chọn:", "Selected:")}{" "}
              <strong className="text-[var(--ink)]">
                <ApplicationName id={appId} />
              </strong>
            </div>
          )}
        </div>
      </Card>

      <ErrorNote message={errorMessage} />

      {/* Top KPI Summary */}
      {(simData || diagData) && (
        <div className={`grid gap-3 sm:grid-cols-2 lg:grid-cols-4 transition-opacity ${isFetching ? "opacity-75" : ""}`}>
          <Card>
            <p className="text-xs text-[var(--muted)]">{tr("Trace đủ điều kiện mô phỏng", "Simulation-eligible traces")}</p>
            <p className="mt-1 text-2xl font-semibold">
              {simData?.eligible_traces ?? 0}
              <span className="ml-1 text-xs font-normal text-[var(--muted)]">/ {simData?.scanned_traces ?? 0}</span>
            </p>
            <p className="mt-1 text-[11px] text-[var(--muted)]">
              Cache: {simData?.excluded_trace_counts.cache_hit ?? 0} · Guardrail:{" "}
              {simData?.excluded_trace_counts.guardrail_blocked ?? 0} · Explicit:{" "}
              {simData?.excluded_trace_counts.explicit_model ?? 0}
            </p>
          </Card>

          <Card>
            <p className="text-xs text-[var(--muted)]">{tr("Phương án trên biên Pareto", "Pareto-optimal configs")}</p>
            <p className="mt-1 text-2xl font-semibold text-[var(--success)]">
              {frontierCount}
              <span className="ml-1 text-xs font-normal text-[var(--muted)]">/ {simData?.points.length ?? 0}</span>
            </p>
            <p className="mt-1 text-[11px] text-[var(--muted)]">
              {tr("Trục chất lượng:", "Quality axis:")} <code>{simData?.pareto_quality_axis ?? "none"}</code>
            </p>
          </Card>

          <Card>
            <p className="text-xs text-[var(--muted)]">{tr("Điểm lỗi đã khoanh vùng", "Localized failure hotspots")}</p>
            <p className="mt-1 text-2xl font-semibold text-[var(--error)]">{diagData?.hotspots.length ?? 0}</p>
            <p className="mt-1 text-[11px] text-[var(--muted)]">
              {tr("Tỷ lệ lỗi:", "Error rate:")} {fmtPct(diagData?.overall_error_rate ?? null)} · Fallback:{" "}
              {fmtPct(diagData?.overall_fallback_rate ?? null)}
            </p>
          </Card>

          <Card>
            <p className="text-xs text-[var(--muted)]">{tr("Chi phí lãng phí do lỗi", "Wasted cost on failures")}</p>
            <p className="mt-1 text-2xl font-semibold">{fmtCost(diagData?.total_wasted_cost_usd ?? "0")}</p>
            <p className="mt-1 text-[11px] text-[var(--muted)]">
              Baseline window: {diagData?.baseline_traces ?? 0} traces
            </p>
          </Card>
        </div>
      )}

      <SegmentTabs
        value={tab}
        onChange={setTab}
        label={tr("Chế độ phân tích", "Analysis mode")}
        panelIdPrefix="trace-sim"
        options={[
          {
            id: "simulation",
            label: tr("Mô phỏng & Biên Pareto", "Quantitative Simulation & Pareto"),
          },
          {
            id: "diagnostics",
            label: tr(
              `Khoanh vùng Điểm lỗi (${diagData?.hotspots.length ?? 0})`,
              `Failure Localization (${diagData?.hotspots.length ?? 0})`,
            ),
          },
        ]}
      />

      {tab === "simulation" && simData && (
        <div className="space-y-4">
          {simData.eligible_traces === 0 ? (
            <EmptyState href="/playground" action={tr("Thử gửi request trong Playground", "Send test requests in Playground")}>
              {tr(
                "Chưa có trace đủ điều kiện trong cửa sổ thời gian này để chạy mô phỏng định lượng.",
                "No eligible traces found in this time window for counterfactual simulation.",
              )}
            </EmptyState>
          ) : (
            <>
              <ParetoChart
                points={simData.points}
                qualityAxis={simData.pareto_quality_axis}
                selectedId={expandedScenarioId}
                onSelect={(id) => setExpandedScenarioId((cur) => (cur === id ? null : id))}
              />

              <ScenarioBuilder
                availableModels={simData.available_models}
                customScenarios={customScenarios}
                onAdd={addCustomScenario}
                onRemove={removeCustomScenario}
                busy={isFetching}
              />

              {/* Quantitative Comparison Table with Pagination + Inline Expandable Row */}
              <Card className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-sm font-semibold">
                      {tr("Bảng so sánh định lượng các kịch bản", "Quantitative Scenario Comparison")}
                    </h2>
                    <p className="text-xs text-[var(--muted)]">
                      {tr(
                        "Nhấn vào bất kỳ hàng nào để xổ chi tiết phân bổ model, độ phủ số đo và cấu hình ngay bên dưới.",
                        "Click any row to expand model distribution, coverage breakdown, and config inline below it.",
                      )}
                    </p>
                  </div>
                  <input
                    className="w-full max-w-xs rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-3 py-1.5 text-xs text-[var(--ink)]"
                    type="search"
                    value={scenarioSearch}
                    onChange={(e) => setScenarioSearch(e.target.value)}
                    placeholder={tr("Lọc kịch bản…", "Filter scenarios…")}
                    aria-label={tr("Lọc kịch bản mô phỏng", "Filter simulation scenarios")}
                  />
                </div>

                <DataTable
                  columns={tableColumns}
                  rows={filteredPoints}
                  rowKey={(pt) => pt.scenario_id}
                  pageSize={8}
                  pageSizeOptions={[5, 8, 15]}
                  empty={tr("Không tìm thấy kịch bản phù hợp.", "No matching scenarios.")}
                  expandedKey={expandedScenarioId}
                  onRowClick={(pt) =>
                    setExpandedScenarioId((cur) => (cur === pt.scenario_id ? null : pt.scenario_id))
                  }
                  renderExpandedRow={(pt) => (
                    <div className="space-y-3 text-xs">
                      <div className="grid gap-3 md:grid-cols-3">
                        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-3">
                          <p className="font-semibold text-[var(--ink)]">
                            {tr("Phân bổ model", "Model distribution")}
                          </p>
                          {pt.metrics.model_distribution.length === 0 ? (
                            <p className="mt-1 text-[var(--muted)]">—</p>
                          ) : (
                            <div className="mt-2 flex flex-wrap gap-1.5">
                              {pt.metrics.model_distribution.map((entry) => (
                                <span
                                  key={entry.model_id}
                                  className="rounded-md border border-[var(--line)] bg-[var(--canvas)] px-2 py-0.5"
                                >
                                  <ModelName id={entry.model_id} />:{" "}
                                  <strong>{entry.request_count}</strong> ({(entry.share * 100).toFixed(1)}%)
                                </span>
                              ))}
                            </div>
                          )}
                        </div>

                        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-3">
                          <p className="font-semibold text-[var(--ink)]">
                            {tr("Độ phủ số đo (Coverage)", "Measurement coverage")}
                          </p>
                          <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-[var(--muted)]">
                            <dt>Cost:</dt>
                            <dd className="text-right font-medium text-[var(--ink)]">
                              {pt.metrics.coverage.cost.available}/{pt.metrics.coverage.cost.total}
                            </dd>
                            <dt>Latency (P50 / Avg):</dt>
                            <dd className="text-right font-medium text-[var(--ink)]">
                              {pt.metrics.p50_latency_ms ?? "N/A"} / {pt.metrics.average_latency_ms ?? "N/A"} ms
                            </dd>
                            <dt>{tr("Trace có xác suất router:", "Traces with router probabilities:")}</dt>
                            <dd className="text-right font-medium text-[var(--ink)]">
                              {pt.metrics.coverage.jev_decisions.available}/{pt.metrics.coverage.jev_decisions.total}
                            </dd>
                            <dt>Fallback risk:</dt>
                            <dd className="text-right font-medium text-[var(--ink)]">
                              {fmtPct(pt.metrics.fallback_risk_rate)}
                            </dd>
                          </dl>
                        </div>

                        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-3">
                          <p className="font-semibold text-[var(--ink)]">
                            {tr("Chi tiết cấu hình", "Configuration details")}
                          </p>
                          <div className="mt-2 space-y-1 text-[var(--muted)]">
                            <div>
                              Mode: <strong className="text-[var(--ink)]">{pt.kind}</strong>
                            </div>
                            {pt.blocked_model_ids.length > 0 && (
                              <div>
                                {tr("Model bị chặn:", "Blocked models:")}{" "}
                                {pt.blocked_model_ids.map((mid, idx) => (
                                  <span key={mid}>
                                    {idx > 0 && ", "}
                                    <ModelName id={mid} />
                                  </span>
                                ))}
                              </div>
                            )}
                            {pt.objective?.max_estimated_cost_usd && (
                              <div>
                                {tr("Trần chi phí/req:", "Cost cap/req:")}{" "}
                                <code>${pt.objective.max_estimated_cost_usd}</code>
                              </div>
                            )}
                            {pt.dominated_by.length > 0 && (
                              <div>
                                {tr("Bị trội bởi:", "Dominated by:")} <code>{pt.dominated_by.join(", ")}</code>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center justify-end gap-2">
                        <button
                          type="button"
                          className={btnGhost}
                          onClick={() => setExpandedScenarioId(null)}
                        >
                          {tr("Thu gọn", "Collapse")}
                        </button>
                        {isAdmin && pt.kind === "smart_routing" && pt.objective && (
                          <button
                            type="button"
                            className={btnPrimary}
                            onClick={() => openDraftModal(pt)}
                          >
                            {tr("Tạo Draft Policy F03 từ kịch bản này", "Create F03 Draft from this scenario")}
                          </button>
                        )}
                      </div>
                    </div>
                  )}
                />

                {/* Transparent Assumptions */}
                {simData.assumptions.length > 0 && (
                  <div className="border-t border-[var(--line)] pt-3 text-[11px] text-[var(--muted)]">
                    <p className="font-semibold">{tr("Giả định & giới hạn mô phỏng:", "Simulation assumptions:")}</p>
                    <ul className="mt-1 list-disc space-y-0.5 pl-4">
                      {simData.assumptions.map((line, i) => (
                        <li key={i}>{line}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </Card>
            </>
          )}
        </div>
      )}

      {tab === "diagnostics" && diagData && (
        <DiagnosticsPanel data={diagData} onSimulateFix={addCustomScenario} />
      )}

      {/* Admin-only Create Draft F03 Modal */}
      {draftTarget && (
        <Modal
          title={tr("Tạo Draft Routing Policy (F03) từ Mô phỏng", "Create Draft Routing Policy (F03) from Simulation")}
          onClose={() => setDraftTarget(null)}
        >
          {createdDraft ? (
            <div className="space-y-4">
              <p className="rounded-md border border-[var(--success)] bg-[var(--success-bg)] px-3 py-2 text-sm text-[var(--success)]">
                {tr(
                  `Đã tạo bản nháp ${createdDraft.version} (trạng thái draft). Policy active production chưa bị thay đổi.`,
                  `Created immutable draft ${createdDraft.version}. Production active policy remains unchanged.`,
                )}
              </p>
              <div className="flex justify-end gap-2">
                <button type="button" className={btnGhost} onClick={() => setDraftTarget(null)}>
                  {tr("Đóng", "Close")}
                </button>
                <Link href="/routing-policy" className={btnPrimary}>
                  {tr("Mở Routing Policy để duyệt", "Open Routing Policy")}
                </Link>
              </div>
            </div>
          ) : (
            <form onSubmit={submitDraft} className="space-y-3">
              <p className="text-xs text-[var(--muted)]">
                {tr(
                  "Thao tác này chỉ tạo phiên bản Draft bất biến theo F03 — không tự kích hoạt production.",
                  "This creates an immutable F03 draft version only — it never auto-activates production.",
                )}
              </p>

              <label className="grid gap-1 text-xs font-medium">
                {tr("Ứng dụng áp dụng", "Target application")}
                <select
                  className={input}
                  required
                  value={draftAppId}
                  onChange={(e) => setDraftAppId(e.target.value)}
                >
                  <option value="" disabled>
                    {tr("Chọn ứng dụng…", "Select application…")}
                  </option>
                  {appIds.map((id) => (
                    <option key={id} value={id}>
                      {names.app(id)}
                    </option>
                  ))}
                </select>
              </label>

              <label className="grid gap-1 text-xs font-medium">
                {tr("Tên Draft Policy", "Draft Policy name")}
                <input
                  className={input}
                  required
                  value={draftName}
                  onChange={(e) => setDraftName(e.target.value)}
                  maxLength={200}
                />
              </label>

              <label className="grid gap-1 text-xs font-medium">
                {tr("Lý do tạo bản nháp (ghi vào audit log)", "Rationale (recorded in audit log)")}
                <textarea
                  className={input}
                  required
                  minLength={3}
                  maxLength={500}
                  rows={3}
                  value={draftReason}
                  onChange={(e) => setDraftReason(e.target.value)}
                />
              </label>

              <ErrorNote message={draftError} />

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  className={btnGhost}
                  onClick={() => setDraftTarget(null)}
                  disabled={createDraftMutation.isPending}
                >
                  {tr("Hủy", "Cancel")}
                </button>
                <button
                  type="submit"
                  className={btnPrimary}
                  disabled={createDraftMutation.isPending || !draftAppId}
                >
                  {createDraftMutation.isPending ? tr("Đang tạo…", "Creating…") : tr("Tạo Draft Policy", "Create Draft Policy")}
                </button>
              </div>
            </form>
          )}
        </Modal>
      )}
    </div>
  );
}
