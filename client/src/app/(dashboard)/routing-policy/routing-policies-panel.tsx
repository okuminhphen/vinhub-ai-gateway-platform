"use client";

import { useState } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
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

function RoutingStatusBadge({ status }: { status: PolicyVersion["status"] }) {
  const [label, tone] = statusMeta(status);
  return <StatusBadge tone={tone}>{label}</StatusBadge>;
}

const STRATEGY_LABELS: Record<RoutingStrategy, () => string> = {
  balanced: () => tr("Balanced (Cân bằng)", "Balanced"),
  cost_optimized: () => tr("Cost-Optimized (Tiết kiệm)", "Cost-Optimized"),
  quality_optimized: () => tr("Quality-Optimized (Chất lượng)", "Quality-Optimized"),
  latency_optimized: () => tr("Latency-Optimized (Tốc độ)", "Latency-Optimized"),
  custom: () => tr("Custom (Tùy chỉnh)", "Custom"),
};

function StrategyBadge({ sr }: { sr?: SmartRoutingObjective | null }) {
  if (!sr) {
    return <StatusBadge tone="amber">{tr("Chưa cấu hình Jev", "No Jev config")}</StatusBadge>;
  }
  const label = STRATEGY_LABELS[sr.strategy]?.() ?? sr.strategy;
  const weights = `${sr.suitability_weight}/${sr.cost_weight}/${sr.latency_weight}`;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <StatusBadge tone="green">{label}</StatusBadge>
      <span className="text-xs text-[var(--muted)]" title={tr("Trọng số Suitability / Cost / Latency", "Suitability / Cost / Latency weights")}>
        ({weights})
      </span>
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
  maxVisible = 4,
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
      <span
        className="inline-flex items-center rounded-md border border-[var(--line)] bg-[var(--canvas)] px-2 py-0.5 text-xs font-medium text-[var(--ink)]"
        title={models
          .filter((m) => m.enabled)
          .map((m) => m.display_name || m.model_name)
          .join(", ")}
      >
        {tr(`Tất cả model đang bật (${enabledCount})`, `All enabled models (${enabledCount})`)}
      </span>
    );
  }
  const visible = ids.slice(0, maxVisible);
  const hiddenCount = ids.length - visible.length;
  return (
    <div className="flex flex-wrap gap-1">
      {visible.map((id) => {
        const m = modelMap.get(id);
        const disabled = m && !m.enabled;
        return (
          <span
            key={id}
            title={m ? `${m.model_name} (${id})` : id}
            className={`inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium ${
              disabled
                ? "border-[var(--error)]/40 bg-[var(--error)]/10 text-[var(--error)]"
                : "border-[var(--line)] bg-[var(--canvas)] text-[var(--ink)]"
            }`}
          >
            {modelLabel(id, modelMap)}
            {disabled ? ` (${tr("tắt", "off")})` : ""}
          </span>
        );
      })}
      {hiddenCount > 0 && (
        <span className="inline-flex items-center rounded-md bg-[var(--soft)] px-2 py-0.5 text-xs text-[var(--muted)]">
          +{hiddenCount}
        </span>
      )}
    </div>
  );
}

function PolicyDetailCard({
  policy,
  appName,
  models,
  modelMap,
  onClose,
  onNewVersion,
  onActivate,
}: {
  policy: PolicyVersion;
  appName: string;
  models: CatalogModel[];
  modelMap: Map<string, CatalogModel>;
  onClose: () => void;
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
    <Card className="space-y-4 border-[var(--brand)]/40">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="text-base font-semibold">{policy.name}</h3>
            <RoutingStatusBadge status={policy.status} />
          </div>
          <p className="text-xs text-[var(--muted)]">
            {tr("Ứng dụng:", "Application:")} <strong className="text-[var(--ink)]">{appName}</strong> ·{" "}
            {tr("Phiên bản:", "Version:")} <code>{policy.version}</code> · Hash:{" "}
            <code>{policy.config_hash.slice(0, 12)}</code>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className={btnGhost} type="button" onClick={onNewVersion}>
            {tr("Phiên bản mới", "New version")}
          </button>
          {onActivate && policy.status !== "active" && (
            <button className={btnPrimary} type="button" onClick={onActivate}>
              {policy.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
            </button>
          )}
          <button className={btnGhost} type="button" onClick={onClose}>
            {tr("Đóng", "Close")}
          </button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Chiến lược Jev", "Jev Strategy")}</p>
          <div className="mt-1">
            <StrategyBadge sr={sr} />
          </div>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Số model trong policy", "Models in policy")}</p>
          <p className="mt-1 text-sm font-semibold">
            {sr && sr.allowed_model_ids.length === 0
              ? tr(`Tất cả đang bật (${effectiveModels.length})`, `All enabled (${effectiveModels.length})`)
              : tr(`${effectiveModels.length} model được chọn`, `${effectiveModels.length} selected models`)}
          </p>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Trần chi phí / request", "Max estimated cost / req")}</p>
          <p className="mt-1 text-sm font-semibold">
            {sr?.max_estimated_cost_usd ? `$${sr.max_estimated_cost_usd}` : tr("Không giới hạn", "No cap")}
          </p>
        </div>
        <div className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Ngưỡng xác suất Jev tối thiểu", "Min Jev probability")}</p>
          <p className="mt-1 text-sm font-semibold">
            {sr?.min_selection_probability != null
              ? `${Math.round(sr.min_selection_probability * 100)}%`
              : tr("Mặc định (không ép)", "Default (none)")}
          </p>
        </div>
      </div>

      <div className="space-y-2">
        <h4 className="text-sm font-semibold">
          {tr("Danh sách Model trong Policy", "Models included in Policy")} ({effectiveModels.length})
        </h4>
        {effectiveModels.length === 0 ? (
          <p className="text-sm text-[var(--muted)]">{tr("Chưa có model khả dụng.", "No eligible models.")}</p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {effectiveModels.map(({ id, model }) => {
              const latestPrice = model?.prices?.[model.prices.length - 1];
              return (
                <div
                  key={id}
                  className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-2.5 text-xs space-y-1"
                >
                  <div className="flex items-center justify-between gap-2">
                    <strong className="text-sm text-[var(--ink)]">{model?.display_name || model?.model_name || id}</strong>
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
                    <p className="text-[11px] text-[var(--muted)]">
                      {tr("Giá:", "Price:")} ${latestPrice.price_in ?? "?"} in / ${latestPrice.price_out ?? "?"} out / 1M tok
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="grid gap-3 border-t border-[var(--line)] pt-3 text-xs sm:grid-cols-3">
        <div>
          <span className="font-semibold text-[var(--muted)]">{tr("Thứ tự dự phòng:", "Fallback order:")}</span>{" "}
          <span>{tr("Tự động theo thứ hạng điểm Jev (#2 → #3…)", "Auto-ranked by Jev score (#2 → #3…)")}</span>
        </div>
        <div>
          <span className="font-semibold text-[var(--muted)]">{tr("Kích hoạt fallback khi:", "Fallback triggers:")}</span>{" "}
          <span>
            {fallbackErrors
              .filter((item) => policy.fallback_on.includes(item.id))
              .map((item) => item.label)
              .join(", ") || tr("không có", "none")}
          </span>
        </div>
        <div>
          <span className="font-semibold text-[var(--muted)]">Response Cache:</span>{" "}
          <span>
            {policy.response_cache?.enabled
              ? `${tr("Bật", "On")} (TTL ${policy.response_cache.ttl_seconds}s · ${policy.response_cache.data_classification ?? "—"})`
              : tr("Tắt", "Off")}
          </span>
        </div>
      </div>
    </Card>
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
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-semibold">
            {policy.name} · <span className="text-[var(--muted)]">{appName}</span>
          </h3>
          <code className="text-xs text-[var(--muted)]">{policy.version}</code>
        </div>
        <button className={btnGhost} type="button" onClick={close}>
          {tr("Đóng", "Close")}
        </button>
      </div>

      <div className="grid gap-3 rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3 text-sm sm:grid-cols-2">
        <div className="space-y-1">
          <p className="text-xs text-[var(--muted)]">{tr("Chiến lược định tuyến Jev", "Jev Routing Strategy")}</p>
          <StrategyBadge sr={policy.smart_routing} />
        </div>
        <div className="space-y-1">
          <p className="text-xs text-[var(--muted)]">{tr("Models trong phiên bản này", "Models in this version")}</p>
          <ModelPoolBadges sr={policy.smart_routing} models={models} modelMap={modelMap} maxVisible={6} />
        </div>
      </div>

      <p className="text-sm text-[var(--muted)]">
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

      <label className="grid gap-1 text-sm">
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
        {tr("Xác nhận", "Confirm")}{" "}
        {action === "rollback" ? tr("khôi phục", "restore") : tr("kích hoạt", "activate")}{" "}
        <code>{policy.version}</code>{" "}
        {tr("cho ứng dụng", "for application")} <strong>{appName}</strong>
      </label>

      <ErrorNote message={error} />

      <div className="flex justify-end gap-2">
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
              await f03Api.activate(policy, null, reason.trim(), action);
              await refresh();
              close();
            })
          }
        >
          {busy ? tr("Đang xử lý…", "Applying…") : actionLabel}
        </button>
      </div>
    </Card>
  );
}

export function RoutingPoliciesPanel({
  policies,
  models,
  apps,
  history,
  refresh,
}: {
  policies: PolicyList;
  models: CatalogModel[];
  apps: Application[];
  history: Activation[];
  refresh: () => Promise<void>;
}) {
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [detail, setDetail] = useState<PolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; appId: string | null; items: PolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const modelMap = new Map(models.map((m) => [m.id, m]));
  const appPolicies = policies.items.filter((p) => p.application_id !== null);
  const policyByApp = new Map(appPolicies.map((p) => [p.application_id, p]));
  const appActiveVersions: ActivePolicyEntry[] = policies.active_versions.filter((v) => v.application_id !== null);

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

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">{tr("Routing Policies đang áp dụng (Dynamic Jev)", "Active Routing Policies (Dynamic Jev)")}</h2>
            <p className="text-xs text-[var(--muted)]">
              {tr("Mỗi ứng dụng áp dụng tối đa 1 phiên bản Routing Policy Jev tại một thời điểm.", "Each application runs at most one active Dynamic Jev Routing Policy version at a time.")}
            </p>
          </div>
          <button
            className={btnPrimary}
            type="button"
            disabled={!models.some((model) => model.enabled)}
            onClick={() => {
              setReview(undefined);
              setDetail(undefined);
              setEdit(null);
            }}
          >
            {tr("Tạo Routing Policy", "Create Routing Policy")}
          </button>
        </div>

        <DataTable
          rows={appActiveVersions}
          rowKey={(row) => row.application_id ?? "unknown"}
          empty={tr("Chưa có ứng dụng nào kích hoạt Routing Policy.", "No application has an active Routing Policy yet.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
            },
            {
              header: tr("Tên policy", "Policy name"),
              cell: (row) => row.name ?? policyByApp.get(row.application_id)?.name ?? "—",
            },
            {
              header: tr("Phiên bản", "Version"),
              cell: (row) => <code>{row.version}</code>,
            },
            {
              header: tr("Chiến lược Jev", "Jev Strategy"),
              cell: (row) => (
                <StrategyBadge sr={row.smart_routing ?? policyByApp.get(row.application_id)?.smart_routing} />
              ),
            },
            {
              header: tr("Models trong policy", "Models in policy"),
              cell: (row) => (
                <ModelPoolBadges
                  sr={row.smart_routing ?? policyByApp.get(row.application_id)?.smart_routing}
                  models={models}
                  modelMap={modelMap}
                />
              ),
            },
            {
              header: tr("Trạng thái", "Status"),
              cell: () => <StatusBadge tone="green">{tr("Đang áp dụng", "Active")}</StatusBadge>,
            },
          ]}
        />
      </Card>

      {detail && (
        <PolicyDetailCard
          policy={detail}
          appName={detail.application_id ? appNames.get(detail.application_id) ?? detail.application_id : "—"}
          models={models}
          modelMap={modelMap}
          onClose={() => setDetail(undefined)}
          onNewVersion={() => {
            setDetail(undefined);
            setReview(undefined);
            setEdit(detail);
          }}
          onActivate={
            detail.status !== "active"
              ? () => {
                  setDetail(undefined);
                  setEdit(undefined);
                  setReview(detail);
                }
              : undefined
          }
        />
      )}

      {edit !== undefined && (
        <RoutingPolicyEditor
          existing={edit}
          existingPolicies={appPolicies}
          models={models}
          apps={apps}
          onCancel={() => setEdit(undefined)}
          onSaved={async (saved) => {
            setEdit(undefined);
            await refresh();
            setReview(saved);
          }}
        />
      )}

      {review && (
        <ActivateRoutingPanel
          policy={review}
          appName={review.application_id ? appNames.get(review.application_id) ?? review.application_id : "—"}
          models={models}
          modelMap={modelMap}
          refresh={refresh}
          close={() => setReview(undefined)}
        />
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Danh sách Routing Policy theo ứng dụng", "Application Routing Policies")}</h2>
        <ErrorNote message={error} />
        <DataTable
          rows={appPolicies}
          rowKey={(row) => row.id}
          empty={tr("Chưa có Routing Policy nào. Bấm “Tạo Routing Policy” để bắt đầu.", "No Routing Policies yet. Click “Create Routing Policy” to start.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
            },
            { header: tr("Tên policy", "Policy name"), cell: (row) => row.name },
            { header: tr("Phiên bản", "Version"), cell: (row) => <code>{row.version}</code> },
            {
              header: tr("Chiến lược Jev", "Jev Strategy"),
              cell: (row) => <StrategyBadge sr={row.smart_routing} />,
            },
            {
              header: tr("Models trong policy", "Models in policy"),
              cell: (row) => <ModelPoolBadges sr={row.smart_routing} models={models} modelMap={modelMap} />,
            },
            {
              header: tr("Trạng thái", "Status"),
              cell: (row) => <RoutingStatusBadge status={row.status} />,
            },
            {
              header: tr("Thao tác", "Actions"),
              cell: (row) => (
                <div className="flex flex-wrap gap-2">
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setEdit(undefined);
                      setReview(undefined);
                      setDetail(row);
                    }}
                  >
                    {tr("Chi tiết", "Details")}
                  </button>
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setReview(undefined);
                      setDetail(undefined);
                      setEdit(row);
                    }}
                  >
                    {tr("Phiên bản mới", "New version")}
                  </button>
                  <button
                    className={btnGhost}
                    type="button"
                    disabled={loadingVersions}
                    onClick={() => void showVersions(row)}
                  >
                    {tr("Lịch sử bản", "Versions")}
                  </button>
                  {row.status !== "active" && (
                    <button
                      className={btnPrimary}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setDetail(undefined);
                        setReview(row);
                      }}
                    >
                      {row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                    </button>
                  )}
                </div>
              ),
            },
          ]}
        />
      </Card>

      {versions && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-semibold">
              {tr("Phiên bản của", "Versions of")} {versions.name}
            </h3>
            <button className={btnGhost} type="button" onClick={() => setVersions(undefined)}>
              {tr("Đóng", "Close")}
            </button>
          </div>
          <DataTable
            rows={versions.items}
            rowKey={(row) => row.version}
            empty={tr("Chưa có phiên bản.", "No versions.")}
            columns={[
              { header: tr("Phiên bản", "Version"), cell: (row) => <code>{row.version}</code> },
              { header: tr("Chiến lược", "Strategy"), cell: (row) => <StrategyBadge sr={row.smart_routing} /> },
              {
                header: tr("Models", "Models"),
                cell: (row) => <ModelPoolBadges sr={row.smart_routing} models={models} modelMap={modelMap} maxVisible={3} />,
              },
              { header: tr("Trạng thái", "Status"), cell: (row) => <RoutingStatusBadge status={row.status} /> },
              { header: "Hash", cell: (row) => <code className="text-xs">{row.config_hash.slice(0, 12)}</code> },
              {
                header: tr("Thao tác", "Action"),
                cell: (row) => (
                  <div className="flex flex-wrap gap-2">
                    <button
                      className={btnGhost}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setReview(undefined);
                        setDetail(row);
                      }}
                    >
                      {tr("Chi tiết", "Details")}
                    </button>
                    {row.status === "active" ? (
                      <span className="self-center text-xs text-[var(--muted)]">{tr("Đang chạy", "Running")}</span>
                    ) : (
                      <button
                        className={btnGhost}
                        type="button"
                        onClick={() => {
                          setEdit(undefined);
                          setDetail(undefined);
                          setReview(row);
                        }}
                      >
                        {row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                      </button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        </Card>
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Lịch sử kích hoạt & khôi phục", "Activation & Rollback History")}</h2>
        <DataTable
          rows={history.filter((h) => h.application_id !== null)}
          rowKey={(row) => row.id}
          empty={tr("Chưa có lịch sử kích hoạt.", "No activation history yet.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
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
                <code className="text-xs">
                  {row.previous_version ? `${row.previous_version} → ${row.version}` : row.version}
                </code>
              ),
            },
            { header: tr("Lý do", "Reason"), cell: (row) => row.reason ?? "—" },
            { header: tr("Thời điểm", "Time"), cell: (row) => new Date(row.created_at).toLocaleString() },
          ]}
        />
      </Card>
    </div>
  );
}
