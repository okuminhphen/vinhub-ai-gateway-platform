"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { queryKeys } from "@/components/QueryProvider";
import { Card, DataTable, EmptyState, ErrorNote, PaginationBar, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SharedPolicyDeploymentPanel } from "@/components/SharedPolicyDeploymentPanel";
import { AUDIT_REASON_MIN_CHARS, auditReasonHint, isAuditReasonValid } from "@/lib/auditReason";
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
import { PolicyLibraryCard } from "../policies/policies-layout";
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

// Chế độ router IRT suy từ chiến lược (src/services/smart_routing/irt_router.py: MODE_BY_STRATEGY).
const IRT_MODE: Record<RoutingStrategy, string> = {
  balanced: "can_bang",
  cost_optimized: "tiet_kiem",
  quality_optimized: "dam_bao",
  latency_optimized: "can_bang",
  custom: "can_bang",
};

const STRATEGY_LABELS: Record<RoutingStrategy, () => string> = {
  balanced: () => tr("Balanced (Cân bằng)", "Balanced"),
  cost_optimized: () => tr("Cost-Optimized (Tiết kiệm)", "Cost-Optimized"),
  quality_optimized: () => tr("Quality-Optimized (Chất lượng)", "Quality-Optimized"),
  latency_optimized: () => tr("Latency-Optimized (Tốc độ)", "Latency-Optimized"),
  custom: () => tr("Custom (Tùy chỉnh)", "Custom"),
};

function StrategyBadge({ sr }: { sr?: SmartRoutingObjective | null }) {
  if (!sr) {
    return <StatusBadge tone="amber">{tr("Chưa cấu hình định tuyến tự động", "No smart routing config")}</StatusBadge>;
  }
  const label = STRATEGY_LABELS[sr.strategy]?.() ?? sr.strategy;
  const mode = IRT_MODE[sr.strategy] ?? "can_bang";
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <StatusBadge tone="green">{label}</StatusBadge>
      <span className="text-xs text-[var(--muted)]" title={tr("Chế độ của router IRT", "IRT router mode")}>
        ({mode})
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
            className={`inline-block max-w-full break-words rounded-md border px-2 py-0.5 text-xs font-medium ${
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
            <RoutingStatusBadge policy={policy} />
          </div>
          <p className="text-xs text-[var(--muted)]">
            {tr("Ứng dụng:", "Application:")} <strong className="text-[var(--ink)]">{appName}</strong> ·{" "}
            {tr("Phiên bản:", "Version:")} <code>{policy.version}</code> · Hash:{" "}
            <code>{policy.config_hash.slice(0, 12)}</code>
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button className={btnGhost} type="button" onClick={onNewVersion}>
            {tr("Tạo bản nháp", "Create draft version")}
          </button>
          {onActivate && (policy.scope === "shared" || policy.status !== "active") && (
            <button className={btnPrimary} type="button" onClick={onActivate}>
              {policy.scope === "shared"
                ? tr("Áp dụng", "Apply")
                : policy.status === "superseded"
                  ? tr("Khôi phục", "Restore")
                  : tr("Kích hoạt", "Activate")}
            </button>
          )}
          <button className={btnGhost} type="button" onClick={onClose}>
            {tr("Đóng", "Close")}
          </button>
        </div>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
          <p className="text-xs text-[var(--muted)]">{tr("Chiến lược định tuyến", "Routing strategy")}</p>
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
          <p className="text-xs text-[var(--muted)]">{tr("Ngưỡng P tối thiểu (τ)", "Min P threshold (τ)")}</p>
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
          <span>{tr("Tự động theo chuỗi dự phòng của router IRT", "Automatic, from the IRT router's fallback chain")}</span>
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
  const reasonValid = isAuditReasonValid(reason);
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
          <p className="text-xs text-[var(--muted)]">{tr("Chiến lược định tuyến", "Routing strategy")}</p>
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
          minLength={AUDIT_REASON_MIN_CHARS}
          maxLength={500}
          value={reason}
          placeholder={auditReasonHint()}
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
              await f03Api.activate(policy, reason.trim(), action);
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

const btnDisclosure = `${btnGhost} aria-expanded:border-[var(--brand)] aria-expanded:bg-[var(--brand-soft)]`;

function RoutingVersionHistory({
  policy,
  models,
  modelMap,
  assignments,
  onClose,
  onDetails,
  onReview,
}: {
  policy: PolicyVersion;
  models: CatalogModel[];
  modelMap: Map<string, CatalogModel>;
  assignments: ActivePolicyEntry[];
  onClose: () => void;
  onDetails: (version: PolicyVersion) => void;
  onReview: (version: PolicyVersion) => void;
}) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(5);
  const { data, isPending, isFetching, error, refetch } = useQuery({
    queryKey: queryKeys.policyVersions(policy.id),
    queryFn: () => f03Api.versions(policy.id),
    staleTime: 0,
  });
  const versions = data?.items ?? [];
  const safePage = Math.min(page, Math.max(1, Math.ceil(versions.length / pageSize)));
  const titleId = `routing-history-title-${policy.id}`;

  return (
    <section id={`routing-history-${policy.id}`} aria-labelledby={titleId} className="min-w-0">
      <Card className="min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 id={titleId} className="text-sm font-semibold">{tr("Lịch sử phiên bản", "Version history")}</h3>
          <button className={btnGhost} type="button" onClick={onClose}>
            {tr("Đóng lịch sử", "Close history")}
          </button>
        </div>
        <div aria-busy={isFetching}>
          {isPending && (
            <p role="status" className="mt-3 text-sm text-[var(--muted)]">
              {tr("Đang tải lịch sử phiên bản…", "Loading version history…")}
            </p>
          )}
          {error && (
            <div className="mt-3 space-y-2">
              <ErrorNote message={messageOf(error)} />
              <button className={btnGhost} type="button" onClick={() => void refetch()} disabled={isFetching}>
                {tr("Thử lại", "Retry")}
              </button>
            </div>
          )}
          {data && (versions.length ? (
            <>
              <ul className="mt-3 divide-y divide-[var(--line)] border-y border-[var(--line)]">
                {versions.slice((safePage - 1) * pageSize, safePage * pageSize).map((version) => {
                  const appCount = assignments.filter((item) => item.version === version.version).length;
                  const isRunning = version.scope !== "shared" && version.status === "active";
                  const actionLabel = version.scope === "shared"
                    ? tr("Áp dụng", "Apply")
                    : version.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate");
                  return (
                    <li key={version.version} className="grid gap-3 px-1 py-3 xl:grid-cols-[minmax(10rem,1fr)_minmax(0,2fr)_auto] xl:items-center">
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                          <code className="break-all text-sm font-medium">{version.version}</code>
                          <RoutingStatusBadge policy={version} />
                        </div>
                        <p className="text-xs text-[var(--muted)]">
                          {tr(`${appCount} app đang dùng`, `${appCount} ${appCount === 1 ? "app" : "apps"} using this version`)}
                        </p>
                      </div>
                      <div className="min-w-0 space-y-2">
                        <StrategyBadge sr={version.smart_routing} />
                        <ModelPoolBadges sr={version.smart_routing} models={models} modelMap={modelMap} maxVisible={3} />
                      </div>
                      <div className="flex flex-wrap items-center gap-2 xl:justify-end">
                        <button className={btnGhost} type="button" onClick={() => onDetails(version)}>
                          {tr("Chi tiết", "Details")}
                        </button>
                        {!isRunning && (
                          <button className={btnGhost} type="button" onClick={() => onReview(version)}>
                            {actionLabel}
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
              <PaginationBar
                page={safePage}
                pageSize={pageSize}
                total={versions.length}
                onPageChange={setPage}
                onPageSizeChange={(size) => {
                  setPageSize(size);
                  setPage(1);
                }}
              />
            </>
          ) : <EmptyState>{tr("Chưa có phiên bản.", "No versions.")}</EmptyState>)}
        </div>
      </Card>
    </section>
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
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [detail, setDetail] = useState<PolicyVersion>();
  const [historyPolicyId, setHistoryPolicyId] = useState<string>();
  const queryClient = useQueryClient();
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(5);

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const modelMap = new Map(models.map((m) => [m.id, m]));
  const appPolicies = policies.items.filter((p) => p.scope === "shared" || p.application_id !== null);
  const query = search.trim().toLowerCase();
  const filteredPolicies = query
    ? appPolicies.filter(
        (p) =>
          p.name.toLowerCase().includes(query) ||
          p.version.toLowerCase().includes(query) ||
          (p.application_id ? (appNames.get(p.application_id) ?? p.application_id).toLowerCase().includes(query) : false),
      )
    : appPolicies;
  const totalPages = Math.max(1, Math.ceil(filteredPolicies.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const visiblePolicies = filteredPolicies.slice((safePage - 1) * pageSize, safePage * pageSize);
  const visiblePolicyIds = new Set(visiblePolicies.map((p) => p.id));
  const appActiveVersions: ActivePolicyEntry[] = policies.active_versions.filter((v) => v.application_id !== null);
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

  async function refreshPolicy(policy: PolicyVersion) {
    const queryKey = queryKeys.policyVersions(policy.id);
    // A history load started before the write must not populate the refreshed view.
    await queryClient.cancelQueries({ queryKey });
    await Promise.all([refresh(), queryClient.invalidateQueries({ queryKey })]);
  }

  async function onDraftSaved(saved: PolicyVersion) {
    setEdit(undefined);
    setReview(saved);
    await refreshPolicy(saved);
  }

  function renderPolicyPanels(policy: PolicyVersion) {
    const policyId = policy.id;
    const showDetail = detail && detail.id === policyId;
    const showEdit = edit && edit.id === policyId;
    const showReview = review && review.id === policyId;
    const showVersionsPanel = historyPolicyId === policyId;
    if (!showDetail && !showEdit && !showReview && !showVersionsPanel) return null;

    return (
      <div className="mt-3 min-w-0 space-y-3 sm:ml-2 sm:border-l-2 sm:border-[var(--line)] sm:pl-3">
        {showDetail && (
          <PolicyDetailCard
            policy={detail}
            appName={
              detail.scope === "shared"
                ? tr("Dùng chung (Shared)", "Shared policy")
                : detail.application_id
                  ? appNames.get(detail.application_id) ?? detail.application_id
                  : "—"
            }
            models={models}
            modelMap={modelMap}
            onClose={() => setDetail(undefined)}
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
        )}

        {showEdit && (
          <RoutingPolicyEditor
            existing={edit}
            existingPolicies={appPolicies}
            models={models}
            runtimeLimits={policies.runtime_limits}
            onCancel={() => setEdit(undefined)}
            onSaved={onDraftSaved}
          />
        )}

        {showVersionsPanel && (
          <RoutingVersionHistory
            key={`history-${policy.version}`}
            policy={policy}
            models={models}
            modelMap={modelMap}
            assignments={appActiveVersions}
            onClose={() => {
              setHistoryPolicyId(undefined);
              document.getElementById(`routing-history-toggle-${policyId}`)?.focus();
            }}
            onDetails={(version) => {
              setEdit(undefined);
              setReview(undefined);
              setDetail(version);
            }}
            onReview={(version) => {
              setEdit(undefined);
              setDetail(undefined);
              setReview(version);
            }}
          />
        )}

        {showReview &&
          (review.scope === "shared" ? (
            <SharedPolicyDeploymentPanel
              key={review.version}
              policy={review}
              apps={apps}
              assignments={appActiveVersions}
              deploy={async (ids, reason) => {
                await f03Api.deploy(review, ids, reason);
                await refreshPolicy(review);
              }}
              onClose={() => setReview(undefined)}
            />
          ) : (
            <ActivateRoutingPanel
              policy={review}
              appName={review.application_id ? appNames.get(review.application_id) ?? review.application_id : "—"}
              models={models}
              modelMap={modelMap}
              refresh={() => refreshPolicy(review)}
              close={() => setReview(undefined)}
            />
          ))}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-[var(--muted)]">{tr(
          "Mỗi app áp dụng một Routing Policy; router IRT chọn model theo chiến lược của policy. Một policy có thể dùng cho nhiều app.",
          "Each app uses one Routing Policy; the IRT router picks models by the policy's strategy. A policy can be shared by multiple apps.",
        )}</p>
        <div className="flex flex-wrap items-center gap-2">
          {appPolicies.length > 0 && (
            <input
              type="search"
              className="w-56 rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-3 py-1.5 text-xs text-[var(--ink)]"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={tr("Tìm Routing Policy…", "Search Routing Policies…")}
              aria-label={tr("Tìm Routing Policy", "Search Routing Policies")}
            />
          )}
          <button
            className={btnPrimary}
            type="button"
            disabled={!models.some((model) => model.enabled)}
            onClick={() => {
              setReview(undefined);
              setDetail(undefined);
              setEdit(edit === null ? undefined : null);
            }}
          >
            + {tr("Tạo policy", "Create policy")}
          </button>
        </div>
      </div>

      {/* Create brand-new policy stays cleanly at top */}
      {edit === null && (
        <RoutingPolicyEditor
          existing={null}
          existingPolicies={appPolicies}
          models={models}
          runtimeLimits={policies.runtime_limits}
          onCancel={() => setEdit(undefined)}
          onSaved={onDraftSaved}
        />
      )}

      {/* Fallback top detail card if deep-linked policy is not on current page */}
      {detail && !visiblePolicyIds.has(detail.id) && (
        <PolicyDetailCard
          policy={detail}
          appName={
            detail.scope === "shared"
              ? tr("Dùng chung (Shared)", "Shared policy")
              : detail.application_id
                ? appNames.get(detail.application_id) ?? detail.application_id
                : "—"
          }
          models={models}
          modelMap={modelMap}
          onClose={() => setDetail(undefined)}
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
      )}

      <ErrorNote message={error} />
      {filteredPolicies.length === 0 && <EmptyState>{tr("Chưa có Routing Policy.", "No Routing Policies yet.")}</EmptyState>}
      {visiblePolicies.map((row) => (
        <div key={row.id}>
          <PolicyLibraryCard name={row.name} version={row.version} status={<RoutingStatusBadge policy={row} />}
            summary={
              <div className="space-y-2">
                <StrategyBadge sr={row.smart_routing} />
                <ModelPoolBadges sr={row.smart_routing} models={models} modelMap={modelMap} maxVisible={6} />
              </div>
            }
            apps={appActiveVersions.flatMap(({ application_id, policy_id, version }) =>
              application_id && policy_id === row.id
                ? [{ id: application_id, name: appNames.get(application_id) ?? application_id, version }] : [])}
            actions={
              <div className="flex w-full flex-wrap items-start justify-between gap-x-4 gap-y-2 border-t border-[var(--line)] pt-3">
                <div className="flex flex-wrap gap-2">
                  <button
                    className={btnDisclosure}
                    type="button"
                    aria-expanded={detail?.id === row.id}
                    onClick={() => {
                      setEdit(undefined);
                      setReview(undefined);
                      setDetail(detail?.id === row.id ? undefined : row);
                    }}
                  >
                    {tr("Chi tiết", "Details")}
                  </button>
                  <button
                    className={btnDisclosure}
                    type="button"
                    id={`routing-history-toggle-${row.id}`}
                    aria-controls={historyPolicyId === row.id ? `routing-history-${row.id}` : undefined}
                    aria-expanded={historyPolicyId === row.id}
                    onClick={() => setHistoryPolicyId((openId) => openId === row.id ? undefined : row.id)}
                  >
                    {tr("Lịch sử phiên bản", "Version history")}
                  </button>
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    className={btnDisclosure}
                    type="button"
                    aria-expanded={edit?.id === row.id}
                    onClick={() => {
                      setReview(undefined);
                      setDetail(undefined);
                      setEdit(edit?.id === row.id ? undefined : row);
                    }}
                  >
                    {tr("Tạo bản nháp", "Create draft version")}
                  </button>
                  {(row.scope === "shared" || row.status !== "active") && (
                    <button
                      className={btnPrimary}
                      type="button"
                      aria-expanded={review?.id === row.id}
                      onClick={() => {
                        setEdit(undefined);
                        setDetail(undefined);
                        setReview(review?.id === row.id ? undefined : row);
                      }}
                    >
                      {row.scope === "shared" ? tr("Áp dụng", "Apply")
                        : row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                    </button>
                  )}
                </div>
              </div>
            }
          />
          {renderPolicyPanels(row)}
        </div>
      ))}

      <PaginationBar
        page={safePage}
        pageSize={pageSize}
        total={filteredPolicies.length}
        onPageChange={setPage}
        onPageSizeChange={setPageSize}
        pageSizeOptions={[5, 10, 20]}
      />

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
