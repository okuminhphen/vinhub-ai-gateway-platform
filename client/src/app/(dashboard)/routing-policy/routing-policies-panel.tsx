"use client";

import { useEffect, useState } from "react";
import { Card, DataTable, ErrorNote, SegmentTabs, SlideOverDrawer, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SharedPolicyDeploymentPanel } from "@/components/SharedPolicyDeploymentPanel";
import type { Application } from "@/lib/f02Api";
import {
  fallbackErrors,
  f03Api,
  messageOf,
  type Activation,
  type ActivePolicyEntry,
  type CatalogModel,
  type PolicyList,
  type PolicyValidation,
  type PolicyVersion,
  type RoutingStrategy,
  type SmartRoutingObjective,
} from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { RoutingPolicyEditor } from "./routing-policy-editor";

function statusMeta(status: PolicyVersion["status"]) {
  if (status === "active") return [tr("Đang áp dụng", "Active"), "green"] as const;
  if (status === "superseded") return [tr("Phiên bản cũ", "Superseded"), "gray"] as const;
  return [tr("Bản nháp", "Draft"), "amber"] as const;
}

function RoutingStatusBadge({ policy }: { policy: PolicyVersion }) {
  const [label, tone] = policy.published_at
    ? [tr("Đã công bố", "Published"), "green"] as const
    : statusMeta(policy.status);
  return <StatusBadge tone={tone}>{label}</StatusBadge>;
}

const STRATEGY_LABELS: Record<RoutingStrategy, () => string> = {
  balanced: () => tr("Balanced", "Balanced"),
  cost_optimized: () => tr("Cost-Optimized", "Cost-Optimized"),
  quality_optimized: () => tr("Quality-Optimized", "Quality-Optimized"),
  latency_optimized: () => tr("Latency-Optimized", "Latency-Optimized"),
  custom: () => tr("Custom", "Custom"),
};

function StrategyWeightsCell({ sr }: { sr?: SmartRoutingObjective | null }) {
  if (!sr) {
    return <StatusBadge tone="amber">{tr("Chưa cấu hình Jev", "No Jev config")}</StatusBadge>;
  }
  const label = STRATEGY_LABELS[sr.strategy]?.() ?? sr.strategy;
  const total = sr.suitability_weight + sr.cost_weight + sr.latency_weight || 1;
  const sPct = Math.round((sr.suitability_weight / total) * 100);
  const cPct = Math.round((sr.cost_weight / total) * 100);
  const lPct = Math.max(0, 100 - sPct - cPct);
  return (
    <div className="w-32 space-y-1">
      <div className="flex items-center justify-between gap-2 text-[11px]">
        <span className="font-semibold text-[var(--ink)]">{label}</span>
        <span className="text-[var(--muted)] tabular-nums" title={tr("Trọng số Suitability / Cost / Latency", "Suitability / Cost / Latency weights")}>
          {sPct}/{cPct}/{lPct}
        </span>
      </div>
      <div className="flex h-1.5 overflow-hidden rounded-full bg-[var(--surface-subtle)]" aria-hidden="true">
        <span style={{ width: `${sPct}%`, backgroundColor: "var(--brand)" }} />
        <span style={{ width: `${cPct}%`, backgroundColor: "var(--hue-2)" }} />
        <span style={{ width: `${lPct}%`, backgroundColor: "var(--hue-3)" }} />
      </div>
    </div>
  );
}

function modelLabel(modelId: string, modelMap: Map<string, CatalogModel>): string {
  const m = modelMap.get(modelId);
  if (!m) return modelId;
  return m.display_name || m.model_name;
}

function ModelPoolBadges({
  sr,
  models,
  modelMap,
  maxVisible = 2,
}: {
  sr?: SmartRoutingObjective | null;
  models: CatalogModel[];
  modelMap: Map<string, CatalogModel>;
  maxVisible?: number;
}) {
  if (!sr) {
    return <span className="text-xs text-[var(--muted)]">—</span>;
  }
  const ids = sr.allowed_model_ids ?? [];
  if (ids.length === 0) {
    const enabledCount = models.filter((m) => m.enabled).length;
    return (
      <StatusBadge tone="gray">
        {tr(`Tất cả bật (${enabledCount})`, `All enabled (${enabledCount})`)}
      </StatusBadge>
    );
  }
  const visible = ids.slice(0, maxVisible);
  const hiddenCount = ids.length - visible.length;
  return (
    <div className="inline-flex items-center gap-1 whitespace-nowrap">
      {visible.map((id) => {
        const m = modelMap.get(id);
        const disabled = m && !m.enabled;
        return (
          <StatusBadge key={id} tone={disabled ? "red" : "gray"}>
            {modelLabel(id, modelMap)}
            {disabled ? ` (${tr("tắt", "off")})` : ""}
          </StatusBadge>
        );
      })}
      {hiddenCount > 0 && <StatusBadge tone="gray">+{hiddenCount}</StatusBadge>}
    </div>
  );
}

function PolicyDetailContent({
  policy,
  appName,
  appliedApps,
  models,
  modelMap,
  onNewVersion,
  onActivate,
}: {
  policy: PolicyVersion;
  appName: string;
  appliedApps: { id: string; name: string; version: string }[];
  models: CatalogModel[];
  modelMap: Map<string, CatalogModel>;
  onNewVersion: () => void;
  onActivate?: () => void;
}) {
  const sr = policy.smart_routing;
  const effectiveModels = sr
    ? sr.allowed_model_ids.length > 0
      ? sr.allowed_model_ids.map((id) => ({ id, model: modelMap.get(id) }))
      : models.filter((m) => m.enabled).map((m) => ({ id: m.id, model: m }))
    : [];

  return (
    <div className="space-y-5 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-3.5">
        <div className="space-y-0.5 text-xs">
          <div>
            {tr("Phạm vi:", "Scope:")} <strong className="text-[var(--ink)]">{appName}</strong> ·{" "}
            {tr("Phiên bản:", "Version:")} <code className="font-mono">{policy.version}</code>
          </div>
          <div className="text-[var(--muted)]">
            Hash: <code className="font-mono">{policy.config_hash.slice(0, 12)}</code>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className={`${btnGhost} h-8 text-xs`} type="button" onClick={onNewVersion}>
            {tr("Phiên bản mới", "New version")}
          </button>
          {onActivate && (policy.scope === "shared" || policy.status !== "active") && (
            <button className={`${btnPrimary} h-8 text-xs`} type="button" onClick={onActivate}>
              {policy.scope === "shared"
                ? tr("Áp dụng", "Apply")
                : policy.status === "superseded"
                  ? tr("Khôi phục", "Restore")
                  : tr("Kích hoạt", "Activate")}
            </button>
          )}
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-[var(--line)] p-3">
          <p className="mb-1.5 text-xs text-[var(--muted)]">{tr("Chiến lược Jev", "Jev Strategy")}</p>
          <StrategyWeightsCell sr={sr} />
        </div>
        <div className="rounded-xl border border-[var(--line)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Trần chi phí / request", "Max estimated cost / req")}</p>
          <p className="mt-1 font-semibold tabular-nums">
            {sr?.max_estimated_cost_usd ? `$${sr.max_estimated_cost_usd}` : tr("Không giới hạn", "No cap")}
          </p>
        </div>
        <div className="rounded-xl border border-[var(--line)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Ngưỡng xác suất Jev tối thiểu", "Min Jev probability")}</p>
          <p className="mt-1 font-semibold tabular-nums">
            {sr?.min_selection_probability != null
              ? `${Math.round(sr.min_selection_probability * 100)}%`
              : tr("Mặc định (không ép)", "Default (none)")}
          </p>
        </div>
        <div className="rounded-xl border border-[var(--line)] p-3">
          <p className="text-xs text-[var(--muted)]">Response Cache</p>
          <p className="mt-1 font-semibold">
            {policy.response_cache?.enabled
              ? `${tr("Bật", "On")} (TTL ${policy.response_cache.ttl_seconds}s · ${policy.response_cache.data_classification ?? "—"})`
              : tr("Tắt", "Off")}
          </p>
        </div>
      </div>

      {appliedApps.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-[var(--muted)]">
            {tr("Ứng dụng đang áp dụng", "Applied applications")} ({appliedApps.length})
          </h4>
          <ul className="divide-y divide-[var(--line)] rounded-xl border border-[var(--line)] text-xs">
            {appliedApps.map((app) => (
              <li key={app.id} className="flex items-center justify-between px-3 py-2">
                <span className="font-medium">{app.name}</span>
                <code className="font-mono text-[var(--muted)]">{app.version}</code>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="space-y-2">
        <h4 className="text-xs font-semibold uppercase tracking-wider text-[var(--muted)]">
          {tr("Models trong Policy", "Models in Policy")} ({effectiveModels.length})
        </h4>
        {effectiveModels.length === 0 ? (
          <p className="text-xs text-[var(--muted)]">{tr("Chưa có model khả dụng.", "No eligible models.")}</p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {effectiveModels.map(({ id, model }) => {
              const latestPrice = model?.prices?.[model.prices.length - 1];
              return (
                <div key={id} className="space-y-1 rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-2.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-[var(--ink)]">{model?.display_name || model?.model_name || id}</strong>
                    {model ? (
                      <StatusBadge tone={model.enabled ? "green" : "amber"}>
                        {model.enabled ? tr("Đang bật", "Enabled") : tr("Đã tắt", "Disabled")}
                      </StatusBadge>
                    ) : (
                      <StatusBadge tone="gray">{tr("Không rõ", "Unknown")}</StatusBadge>
                    )}
                  </div>
                  <p className="font-mono text-[11px] text-[var(--muted)]">{model?.model_name ?? id}</p>
                  {latestPrice && (
                    <p className="text-[11px] text-[var(--muted)] tabular-nums">
                      ${latestPrice.price_in ?? "?"} in / ${latestPrice.price_out ?? "?"} out / 1M tok
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="rounded-xl border border-[var(--line)] p-3 text-xs text-[var(--muted)]">
        <strong className="text-[var(--ink)]">{tr("Kích hoạt fallback khi:", "Fallback triggers:")}</strong>{" "}
        {fallbackErrors
          .filter((item) => policy.fallback_on.includes(item.id))
          .map((item) => item.label)
          .join(", ") || tr("không có", "none")}
      </div>
    </div>
  );
}

function ActivateRoutingPanel({
  policy,
  appName,
  models,
  modelMap,
  refresh,
  close,
}: {
  policy: PolicyVersion;
  appName: string;
  models: CatalogModel[];
  modelMap: Map<string, CatalogModel>;
  refresh: () => Promise<void>;
  close: () => void;
}) {
  const [validation, setValidation] = useState<PolicyValidation>();
  const [confirmed, setConfirmed] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const action: Activation["action"] = policy.status === "superseded" ? "rollback" : "activate";
  const reasonValid = reason.trim().length >= 10;
  const actionLabel =
    action === "rollback"
      ? tr("Khôi phục phiên bản", "Restore version")
      : tr("Kích hoạt phiên bản", "Activate version");

  async function runAction(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-4">
      <div className="grid gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-3.5 text-sm sm:grid-cols-2">
        <div className="space-y-1.5">
          <p className="text-xs text-[var(--muted)]">{tr("Chiến lược định tuyến Jev", "Jev Routing Strategy")}</p>
          <StrategyWeightsCell sr={policy.smart_routing} />
        </div>
        <div className="space-y-1.5">
          <p className="text-xs text-[var(--muted)]">{tr("Models trong phiên bản này", "Models in this version")}</p>
          <ModelPoolBadges sr={policy.smart_routing} models={models} modelMap={modelMap} maxVisible={6} />
        </div>
      </div>

      <p className="text-xs text-[var(--muted)]">
        {tr("Thử model dự phòng khi:", "Fallback triggers:")}{" "}
        {fallbackErrors
          .filter((item) => policy.fallback_on.includes(item.id))
          .map((item) => item.label)
          .join(", ") || tr("không có", "none")}
      </p>

      <div className="flex flex-wrap items-center gap-3">
        <button
          className={btnGhost}
          type="button"
          disabled={busy}
          onClick={() =>
            void runAction(async () => {
              setValidation(await f03Api.validate(policy));
              setConfirmed(false);
            })
          }
        >
          {tr("Kiểm tra cấu hình", "Validate configuration")}
        </button>
        {validation?.valid && (
          <StatusBadge tone="green">{tr("Cấu hình hợp lệ", "Valid configuration")}</StatusBadge>
        )}
      </div>

      {validation && !validation.valid && (
        <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-[var(--error)]">
          {validation.issues.map((issue) => (
            <li key={issue.code + issue.path}>
              <code>{issue.path}</code> · {issue.message}
            </li>
          ))}
        </ul>
      )}

      <label className="grid gap-1 text-sm font-medium">
        {tr("Lý do áp dụng / khôi phục", "Activation / restore reason")}
        <textarea
          className={input}
          rows={2}
          minLength={10}
          maxLength={500}
          value={reason}
          placeholder={tr("Nhập tối thiểu 10 ký tự để lưu audit…", "Enter at least 10 characters for audit log…")}
          onChange={(event) => {
            setReason(event.target.value);
            setConfirmed(false);
          }}
        />
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={busy || !reasonValid || policy.status === "active" || (validation !== undefined && !validation.valid)}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        <span>
          {tr("Xác nhận", "Confirm")}{" "}
          {action === "rollback" ? tr("khôi phục", "restore") : tr("kích hoạt", "activate")}{" "}
          <code>{policy.version}</code>{" "}
          {tr("cho ứng dụng", "for application")} <strong>{appName}</strong>
        </span>
      </label>

      <ErrorNote message={error} />

      <div className="flex justify-end gap-2 border-t border-[var(--line)] pt-3">
        <button className={btnGhost} type="button" onClick={close} disabled={busy}>
          {tr("Hủy", "Cancel")}
        </button>
        <button
          className={btnPrimary}
          type="button"
          disabled={
            busy ||
            !confirmed ||
            !reasonValid ||
            policy.status === "active" ||
            (validation !== undefined && !validation.valid)
          }
          onClick={() =>
            void runAction(async () => {
              await f03Api.activate(policy, reason.trim(), action);
              await refresh();
              close();
            })
          }
        >
          {busy ? tr("Đang xử lý…", "Applying…") : actionLabel}
        </button>
      </div>
    </div>
  );
}

export function RoutingPoliciesPanel({
  policies,
  models,
  apps,
  history,
  refresh,
  target,
}: {
  policies: PolicyList;
  models: CatalogModel[];
  apps: Application[];
  history: Activation[];
  refresh: () => Promise<void>;
  target?: { policyId: string; policyVersion: string };
}) {
  const [subTab, setSubTab] = useState<"library" | "history">("library");
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [detail, setDetail] = useState<PolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; appId: string | null; items: PolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const modelMap = new Map(models.map((m) => [m.id, m]));
  const appPolicies = policies.items.filter((p) => p.scope === "shared" || p.application_id !== null);
  const appActiveVersions: ActivePolicyEntry[] = policies.active_versions.filter((v) => v.application_id !== null);
  const historyRows = history.filter((h) => h.application_id !== null);
  const targetId = target?.policyId;
  const targetVersion = target?.policyVersion;

  useEffect(() => {
    if (!targetId || !targetVersion) return;
    let mounted = true;
    f03Api.versions(targetId).then(({ items }) => {
      if (!mounted) return;
      const selected = items.find((item) => item.version === targetVersion);
      if (selected) setDetail(selected);
      else setError(tr("Không tìm thấy phiên bản policy.", "Policy version not found."));
    }).catch((failure) => { if (mounted) setError(messageOf(failure)); });
    return () => { mounted = false; };
  }, [targetId, targetVersion]);

  async function showVersions(policy: PolicyVersion) {
    setLoadingVersions(true);
    setError("");
    try {
      const res = await f03Api.versions(policy.id);
      setVersions({ name: policy.name, appId: policy.application_id, items: res.items });
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setLoadingVersions(false);
    }
  }

  const appliedFor = (policyId: string) =>
    appActiveVersions.flatMap(({ application_id, policy_id, version }) =>
      application_id && policy_id === policyId
        ? [{ id: application_id, name: appNames.get(application_id) ?? application_id, version }]
        : [],
    );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <SegmentTabs
          label={tr("Chế độ xem Routing Policy", "Routing Policy sections")}
          value={subTab}
          onChange={setSubTab}
          options={[
            { id: "library", label: `${tr("Thư viện Policy", "Policy Library")} · ${appPolicies.length}` },
            { id: "history", label: `${tr("Lịch sử áp dụng", "Activation History")} · ${historyRows.length}` },
          ]}
        />
        <button
          className={btnPrimary}
          type="button"
          disabled={!models.some((model) => model.enabled)}
          onClick={() => {
            setReview(undefined);
            setDetail(undefined);
            setVersions(undefined);
            setEdit(null);
          }}
        >
          + {tr("Tạo policy", "Create policy")}
        </button>
      </div>

      <ErrorNote message={error} />

      {subTab === "library" ? (
        <Card className="overflow-hidden p-0">
          <DataTable
            rows={appPolicies}
            rowKey={(row) => row.id}
            empty={tr("Chưa có Routing Policy.", "No Routing Policies yet.")}
            columns={[
              {
                header: tr("Tên Policy", "Policy Name"),
                cell: (row) => (
                  <div>
                    <div className="font-semibold text-[var(--ink)]">{row.name}</div>
                    <div className="text-[11px] text-[var(--muted)]">
                      {row.response_cache?.enabled ? `Cache ${row.response_cache.ttl_seconds}s` : tr("Cache tắt", "Cache off")}
                      {" · "}
                      {row.fallback_on.length} {tr("lỗi fallback", "fallback triggers")}
                    </div>
                  </div>
                ),
              },
              {
                header: tr("Phiên bản & Trạng thái", "Version & Status"),
                cell: (row) => (
                  <div className="flex items-center gap-1.5">
                    <code className="font-mono text-xs">{row.version}</code>
                    <RoutingStatusBadge policy={row} />
                  </div>
                ),
              },
              {
                header: tr("Trọng số Jev", "Jev Objective Weights"),
                cell: (row) => <StrategyWeightsCell sr={row.smart_routing} />,
              },
              {
                header: "Model Pool",
                cell: (row) => <ModelPoolBadges sr={row.smart_routing} models={models} modelMap={modelMap} maxVisible={1} />,
              },
              {
                header: tr("Ứng dụng", "Applied Apps"),
                cell: (row) => {
                  const appsList = appliedFor(row.id);
                  return appsList.length ? (
                    <StatusBadge tone="brand">
                      {appsList.length} {appsList.length === 1 ? "app" : "apps"}
                    </StatusBadge>
                  ) : (
                    <span className="text-xs text-[var(--muted)]">0 apps</span>
                  );
                },
              },
              {
                header: tr("Thao tác", "Actions"),
                className: "text-right",
                cell: (row) => (
                  <div className="inline-flex items-center justify-end gap-1">
                    <button
                      className={`${btnGhost} h-7 px-2 text-xs`}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setReview(undefined);
                        setVersions(undefined);
                        setDetail(row);
                      }}
                    >
                      {tr("Chi tiết", "Details")}
                    </button>
                    <button
                      className={`${btnGhost} h-7 px-2 text-xs`}
                      type="button"
                      onClick={() => {
                        setReview(undefined);
                        setDetail(undefined);
                        setVersions(undefined);
                        setEdit(row);
                      }}
                    >
                      {tr("Bản mới", "New ver.")}
                    </button>
                    <button
                      className={`${btnGhost} h-7 px-2 text-xs`}
                      type="button"
                      disabled={loadingVersions}
                      onClick={() => void showVersions(row)}
                    >
                      {tr("Lịch sử", "History")}
                    </button>
                    {(row.scope === "shared" || row.status !== "active") && (
                      <button
                        className={`${btnPrimary} h-7 px-2.5 text-xs`}
                        type="button"
                        onClick={() => {
                          setEdit(undefined);
                          setDetail(undefined);
                          setVersions(undefined);
                          setReview(row);
                        }}
                      >
                        {row.scope === "shared" ? tr("Áp dụng", "Apply")
                          : row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                      </button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        </Card>
      ) : (
        <Card className="overflow-hidden p-0">
          <DataTable
            rows={historyRows}
            rowKey={(row) => row.id}
            empty={tr("Chưa có lịch sử kích hoạt.", "No activation history yet.")}
            columns={[
              {
                header: tr("Ứng dụng", "Application"),
                cell: (row) => <span className="font-medium">{row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"}</span>,
              },
              {
                header: tr("Hành động", "Action"),
                cell: (row) => (
                  <StatusBadge tone={row.action === "rollback" ? "amber" : "green"}>
                    {row.action === "rollback" ? tr("Khôi phục", "Rollback") : tr("Kích hoạt", "Activate")}
                  </StatusBadge>
                ),
              },
              {
                header: tr("Phiên bản", "Version"),
                cell: (row) => (
                  <code className="font-mono text-xs">
                    {row.previous_version ? `${row.previous_version} → ${row.version}` : row.version}
                  </code>
                ),
              },
              { header: tr("Lý do", "Reason"), cell: (row) => <span className="text-xs text-[var(--muted)]">{row.reason ?? "—"}</span> },
              { header: tr("Thời điểm", "Time"), cell: (row) => <span className="text-xs text-[var(--muted)] tabular-nums">{new Date(row.created_at).toLocaleString()}</span> },
            ]}
          />
        </Card>
      )}

      {detail && (
        <SlideOverDrawer
          title={detail.name}
          subtitle={`${tr("Chi tiết Routing Policy", "Routing Policy details")} · ${detail.version}`}
          headerBadge={<RoutingStatusBadge policy={detail} />}
          size="lg"
          onClose={() => setDetail(undefined)}
        >
          <PolicyDetailContent
            policy={detail}
            appName={
              detail.scope === "shared"
                ? tr("Dùng chung (Shared)", "Shared policy")
                : detail.application_id
                  ? appNames.get(detail.application_id) ?? detail.application_id
                  : "—"
            }
            appliedApps={appliedFor(detail.id)}
            models={models}
            modelMap={modelMap}
            onNewVersion={() => {
              setDetail(undefined);
              setReview(undefined);
              setEdit(detail);
            }}
            onActivate={
              detail.scope === "shared" || detail.status !== "active"
                ? () => {
                    setDetail(undefined);
                    setEdit(undefined);
                    setReview(detail);
                  }
                : undefined
            }
          />
        </SlideOverDrawer>
      )}

      {edit !== undefined && (
        <SlideOverDrawer
          title={edit ? tr("Tạo phiên bản Routing Policy mới", "Create new Routing Policy version") : tr("Tạo Routing Policy mới", "Create shared Routing Policy")}
          subtitle={edit ? `${edit.name} (${edit.version})` : tr("Cấu hình chiến lược Dynamic Jev, model pool và cache", "Configure Dynamic Jev strategy, model pool and cache")}
          size="xl"
          onClose={() => setEdit(undefined)}
        >
          <RoutingPolicyEditor
            existing={edit}
            existingPolicies={appPolicies}
            models={models}
            onCancel={() => setEdit(undefined)}
            onSaved={async (saved) => {
              setEdit(undefined);
              await refresh();
              setReview(saved);
            }}
          />
        </SlideOverDrawer>
      )}

      {review && (
        <SlideOverDrawer
          title={review.name}
          subtitle={`${review.version} · ${review.scope === "shared" ? tr("Triển khai cho ứng dụng", "Deploy to applications") : tr("Xác nhận kích hoạt / khôi phục", "Confirm activation / restore")}`}
          headerBadge={<RoutingStatusBadge policy={review} />}
          size="lg"
          onClose={() => setReview(undefined)}
        >
          {review.scope === "shared" ? (
            <SharedPolicyDeploymentPanel
              key={review.version}
              policy={review}
              apps={apps}
              assignments={appActiveVersions}
              deploy={async (ids, reason) => {
                await f03Api.deploy(review, ids, reason);
                setVersions(undefined);
                await refresh();
              }}
              onClose={() => setReview(undefined)}
            />
          ) : (
            <ActivateRoutingPanel
              policy={review}
              appName={review.application_id ? appNames.get(review.application_id) ?? review.application_id : "—"}
              models={models}
              modelMap={modelMap}
              refresh={refresh}
              close={() => setReview(undefined)}
            />
          )}
        </SlideOverDrawer>
      )}

      {versions && (
        <SlideOverDrawer
          title={`${tr("Phiên bản của", "Versions of")} ${versions.name}`}
          subtitle={tr("So sánh cấu hình, khôi phục hoặc triển khai phiên bản", "Compare versions, restore, or deploy")}
          size="xl"
          onClose={() => setVersions(undefined)}
        >
          <DataTable
            rows={versions.items}
            rowKey={(row) => row.version}
            empty={tr("Chưa có phiên bản.", "No versions.")}
            columns={[
              { header: tr("Phiên bản", "Version"), cell: (row) => <code className="font-mono text-xs">{row.version}</code> },
              { header: tr("Chiến lược", "Strategy"), cell: (row) => <StrategyWeightsCell sr={row.smart_routing} /> },
              {
                header: tr("Models", "Models"),
                cell: (row) => <ModelPoolBadges sr={row.smart_routing} models={models} modelMap={modelMap} maxVisible={1} />,
              },
              { header: tr("Trạng thái", "Status"), cell: (row) => <RoutingStatusBadge policy={row} /> },
              {
                header: tr("App đang dùng", "Apps"),
                cell: (row) => appActiveVersions.filter((item) => item.version === row.version).length,
              },
              {
                header: tr("Thao tác", "Action"),
                className: "text-right",
                cell: (row) => (
                  <div className="inline-flex flex-wrap gap-1.5">
                    <button
                      className={`${btnGhost} h-7 px-2 text-xs`}
                      type="button"
                      onClick={() => {
                        setVersions(undefined);
                        setEdit(undefined);
                        setReview(undefined);
                        setDetail(row);
                      }}
                    >
                      {tr("Chi tiết", "Details")}
                    </button>
                    {row.scope !== "shared" && row.status === "active" ? (
                      <span className="self-center text-xs text-[var(--muted)]">{tr("Đang chạy", "Running")}</span>
                    ) : (
                      <button
                        className={`${btnPrimary} h-7 px-2 text-xs`}
                        type="button"
                        onClick={() => {
                          setVersions(undefined);
                          setEdit(undefined);
                          setDetail(undefined);
                          setReview(row);
                        }}
                      >
                        {row.scope === "shared"
                          ? tr("Áp dụng", "Apply")
                          : row.status === "superseded"
                            ? tr("Khôi phục", "Restore")
                            : tr("Kích hoạt", "Activate")}
                      </button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        </SlideOverDrawer>
      )}
    </div>
  );
}
