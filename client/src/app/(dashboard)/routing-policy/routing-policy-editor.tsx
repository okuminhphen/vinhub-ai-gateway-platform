"use client";

import { useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import {
  fallbackErrors,
  f03Api,
  messageOf,
  type CatalogModel,
  type FallbackError,
  type PolicyInput,
  type PolicyVersion,
  type ResponseCachePolicy,
  type RoutingStrategy,
  type SmartRoutingObjective,
} from "@/lib/f03Api";
import { tr } from "@/lib/i18n";

const labelCls = "grid gap-1 text-sm font-medium";
const groupFields = "grid gap-3 sm:grid-cols-2";

const STRATEGY_DEFAULTS: Record<RoutingStrategy, [number, number, number]> = {
  balanced: [0.5, 0.3, 0.2],
  cost_optimized: [0.3, 0.55, 0.15],
  quality_optimized: [0.75, 0.15, 0.1],
  latency_optimized: [0.3, 0.15, 0.55],
  custom: [0.5, 0.3, 0.2],
};

export function RoutingPolicyEditor({
  existing,
  existingPolicies,
  models,
  apps,
  onSaved,
  onCancel,
}: {
  existing: PolicyVersion | null;
  existingPolicies: PolicyVersion[];
  models: CatalogModel[];
  apps: Application[];
  onSaved: (policy: PolicyVersion) => Promise<void>;
  onCancel: () => void;
}) {
  const usedAppIds = new Set(
    existingPolicies.map((p) => p.application_id).filter((id): id is string => Boolean(id)),
  );
  const selectableApps = existing ? apps : apps.filter((app) => !usedAppIds.has(app.id));

  const initSr = existing?.smart_routing;
  const [name, setName] = useState(existing?.name ?? "");
  const [appId, setAppId] = useState(existing?.application_id ?? selectableApps[0]?.id ?? "");
  const [strategy, setStrategy] = useState<RoutingStrategy>(initSr?.strategy ?? "balanced");
  const [wSuit, setWSuit] = useState(String(initSr?.suitability_weight ?? 0.5));
  const [wCost, setWCost] = useState(String(initSr?.cost_weight ?? 0.3));
  const [wLat, setWLat] = useState(String(initSr?.latency_weight ?? 0.2));
  const [allowedModels, setAllowedModels] = useState<string[]>(initSr?.allowed_model_ids ?? []);
  const [explicitFallbacks, setExplicitFallbacks] = useState<string[]>(initSr?.explicit_fallback_models ?? []);
  const [maxEstCost, setMaxEstCost] = useState(initSr?.max_estimated_cost_usd ?? "");
  const [minProb, setMinProb] = useState(
    initSr?.min_selection_probability != null ? String(initSr.min_selection_probability) : "",
  );
  const [fallbackOn, setFallbackOn] = useState<FallbackError[]>(
    () => existing?.fallback_on ?? fallbackErrors.filter((item) => item.id !== "auth").map((item) => item.id),
  );
  const [cacheEnabled, setCacheEnabled] = useState(existing?.response_cache?.enabled ?? false);
  const [cacheTtl, setCacheTtl] = useState(String(existing?.response_cache?.ttl_seconds ?? 300));
  const [cacheData, setCacheData] = useState<ResponseCachePolicy["data_classification"]>(
    existing?.response_cache?.data_classification ?? null,
  );
  const [cloneSourceId, setCloneSourceId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const enabledModels = models.filter((model) => model.enabled);
  const cacheActive = Boolean(appId) && cacheEnabled;

  function selectStrategy(next: RoutingStrategy) {
    setStrategy(next);
    if (next !== "custom") {
      const [s, c, l] = STRATEGY_DEFAULTS[next];
      setWSuit(String(s));
      setWCost(String(c));
      setWLat(String(l));
    }
  }

  function applyClone(policyId: string) {
    setCloneSourceId(policyId);
    const source = existingPolicies.find((p) => p.id === policyId);
    if (!source) return;
    if (source.smart_routing) {
      setStrategy(source.smart_routing.strategy);
      setWSuit(String(source.smart_routing.suitability_weight));
      setWCost(String(source.smart_routing.cost_weight));
      setWLat(String(source.smart_routing.latency_weight));
      setAllowedModels([...source.smart_routing.allowed_model_ids]);
      setExplicitFallbacks([...source.smart_routing.explicit_fallback_models]);
      setMaxEstCost(source.smart_routing.max_estimated_cost_usd ?? "");
      setMinProb(
        source.smart_routing.min_selection_probability != null
          ? String(source.smart_routing.min_selection_probability)
          : "",
      );
    }
    setFallbackOn(source.fallback_on.length ? [...source.fallback_on] : ["timeout", "rate_limited", "server_error", "connection"]);
    setCacheEnabled(Boolean(source.response_cache?.enabled));
    setCacheTtl(String(source.response_cache?.ttl_seconds ?? 300));
    setCacheData(source.response_cache?.data_classification ?? null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!appId) {
      setError(tr("Chọn một ứng dụng cho routing policy.", "Select an application for this routing policy."));
      return;
    }
    if (!fallbackOn.length) {
      setError(
        tr(
          "Chọn ít nhất một loại lỗi được thử model dự phòng.",
          "Choose at least one error type that triggers fallback models.",
        ),
      );
      return;
    }

    const parsedMinProb = minProb.trim() ? Number(minProb.trim()) : null;
    if (parsedMinProb !== null && (Number.isNaN(parsedMinProb) || parsedMinProb < 0 || parsedMinProb > 1)) {
      setError(tr("Ngưỡng xác suất chọn Jev phải nằm trong [0, 1].", "Min selection probability must be between 0 and 1."));
      return;
    }

    const smartRouting: SmartRoutingObjective = {
      strategy,
      suitability_weight: Number(wSuit) || 0.5,
      cost_weight: Number(wCost) || 0.3,
      latency_weight: Number(wLat) || 0.2,
      allowed_model_ids: allowedModels,
      allowed_provider_ids: [],
      max_estimated_cost_usd: maxEstCost.trim() || null,
      min_selection_probability: parsedMinProb,
      explicit_fallback_models: explicitFallbacks,
    };

    const values: Omit<PolicyInput, "application_id"> = {
      name: name.trim(),
      rules: [],
      smart_routing: smartRouting,
      uncertain_difficulty: "medium",
      on_exhausted: "error",
      global_fallback_models: [],
      fallback_on: fallbackOn,
      injection_action: "flag",
      response_cache: {
        enabled: cacheActive,
        ttl_seconds: cacheActive ? Number(cacheTtl) : (existing?.response_cache?.ttl_seconds ?? 300),
        data_classification: cacheActive ? cacheData : (existing?.response_cache?.data_classification ?? null),
      },
      constraints: {
        max_cost_per_request_usd: null,
        quality_floor: null,
        max_latency_ms: null,
      },
    };

    setBusy(true);
    setError("");
    try {
      const saved = existing
        ? await f03Api.editPolicy(existing.id, values)
        : await f03Api.addPolicy({ ...values, application_id: appId });
      await onSaved(saved);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <div className="mb-4">
        <h2 className="font-semibold">
          {existing
            ? tr("Tạo phiên bản Routing Policy mới (Dynamic Jev)", "Create new Dynamic Routing Policy version")
            : tr("Tạo Dynamic Routing Policy (Jev · 1 App = 1 Policy)", "Create Dynamic Routing Policy (Jev · 1 App = 1 Policy)")}
        </h2>
        <p className="text-xs text-[var(--muted)]">
          {tr(
            "Jev đánh giá từng model theo hồ sơ năng lực và mục tiêu tối ưu — không còn chia tier Easy/Medium/Hard cố định.",
            "Jev evaluates individual candidate models dynamically by capability profile and policy objective — no static Easy/Medium/Hard tiers.",
          )}
        </p>
      </div>

      {!existing && selectableApps.length === 0 ? (
        <div className="space-y-3">
          <p className="text-sm text-[var(--muted)]">
            {tr(
              "Tất cả ứng dụng hiện có đều đã có Routing Policy. Hãy chọn “Phiên bản mới” trên policy của ứng dụng cần chỉnh sửa.",
              "All applications already have a Routing Policy. Choose “New version” on an existing policy to update it.",
            )}
          </p>
          <button className={btnGhost} type="button" onClick={onCancel}>
            {tr("Quay lại", "Back")}
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <fieldset disabled={busy} className="space-y-5">
            <div className={groupFields}>
              <label className={labelCls}>
                {tr("Tên policy", "Policy name")}
                <input
                  className={input}
                  name="name"
                  maxLength={200}
                  required
                  value={name}
                  placeholder={tr("VD: Dynamic Routing cho Support Bot", "e.g. Support Bot Dynamic Routing")}
                  onChange={(event) => setName(event.target.value)}
                />
              </label>

              <label className={labelCls}>
                {tr("Ứng dụng áp dụng", "Target application")}
                <select
                  className={input}
                  name="application_id"
                  value={appId}
                  required
                  disabled={Boolean(existing)}
                  onChange={(event) => {
                    setAppId(event.target.value);
                    setCacheEnabled(false);
                    setCacheTtl("300");
                    setCacheData(null);
                  }}
                >
                  <option value="">{tr("Chọn ứng dụng", "Choose an application")}</option>
                  {selectableApps.map((app) => (
                    <option key={app.id} value={app.id}>
                      {app.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {!existing && existingPolicies.length > 0 && (
              <div className="rounded-md border border-[var(--line)] bg-[var(--soft)] p-3">
                <label className={labelCls}>
                  {tr("Sao chép cấu hình từ policy khác (tùy chọn)", "Clone configuration from another policy (optional)")}
                  <select className={input} value={cloneSourceId} onChange={(event) => applyClone(event.target.value)}>
                    <option value="">{tr("— Cấu hình từ đầu —", "— Start from scratch —")}</option>
                    {existingPolicies.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.version})
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}

            {/* Dynamic Jev Strategy & Weights */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("Chiến lược định tuyến thông minh (Jev)", "Smart Routing Strategy (Jev Decision Model)")}
              </legend>
              <div className={groupFields}>
                <label className={labelCls}>
                  {tr("Chiến lược tối ưu", "Routing strategy")}
                  <select
                    className={input}
                    value={strategy}
                    onChange={(event) => selectStrategy(event.target.value as RoutingStrategy)}
                  >
                    <option value="balanced">{tr("Cân bằng (Balanced)", "Balanced (50% suitability / 30% cost / 20% latency)")}</option>
                    <option value="cost_optimized">{tr("Ưu tiên chi phí (Cost-oriented)", "Cost-oriented")}</option>
                    <option value="quality_optimized">{tr("Ưu tiên độ phù hợp/năng lực (Quality-oriented)", "Quality / Capability-oriented")}</option>
                    <option value="latency_optimized">{tr("Ưu tiên độ trễ thấp (Latency-oriented)", "Latency-oriented")}</option>
                    <option value="custom">{tr("Trọng số tùy chỉnh (Custom weights)", "Custom weights")}</option>
                  </select>
                </label>

                <label className={labelCls}>
                  {tr("Ngưỡng xác suất chọn Jev tối thiểu (0–1, tùy chọn)", "Min Jev selection probability (0–1, optional)")}
                  <input
                    className={input}
                    type="number"
                    min="0"
                    max="1"
                    step="0.05"
                    value={minProb}
                    placeholder="0.40"
                    onChange={(event) => setMinProb(event.target.value)}
                  />
                </label>
              </div>

              {strategy === "custom" && (
                <div className="grid gap-3 sm:grid-cols-3">
                  <label className={labelCls}>
                    {tr("Trọng số năng lực (Suitability)", "Suitability weight")}
                    <input className={input} type="number" min="0" max="1" step="0.05" value={wSuit} onChange={(e) => setWSuit(e.target.value)} />
                  </label>
                  <label className={labelCls}>
                    {tr("Trọng số chi phí (Cost)", "Cost weight")}
                    <input className={input} type="number" min="0" max="1" step="0.05" value={wCost} onChange={(e) => setWCost(e.target.value)} />
                  </label>
                  <label className={labelCls}>
                    {tr("Trọng số độ trễ (Latency)", "Latency weight")}
                    <input className={input} type="number" min="0" max="1" step="0.05" value={wLat} onChange={(e) => setWLat(e.target.value)} />
                  </label>
                </div>
              )}

              <label className={labelCls}>
                {tr("Chi phí ước lượng tối đa mỗi request (USD, để trống = không giới hạn)", "Max estimated request cost (USD, blank = unlimited)")}
                <input
                  className={input}
                  type="number"
                  min="0"
                  step="any"
                  value={maxEstCost}
                  placeholder="0.02"
                  onChange={(event) => setMaxEstCost(event.target.value)}
                />
              </label>
            </fieldset>

            {/* Candidate Pool & Explicit Fallbacks */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("Phạm vi model được phép & Dự phòng", "Allowed Candidate Models & Fallbacks")}
              </legend>
              <p className="text-xs text-[var(--muted)]">
                {tr(
                  "Để trống “Model được phép” để tự động khám phá mọi model đang bật trong Model Registry (zero-shot onboarding cho model mới).",
                  "Leave “Allowed models” empty to dynamically discover all enabled models from the Model Registry (zero-shot onboarding for new models).",
                )}
              </p>
              <div className="space-y-1">
                <p className="text-xs font-medium text-[var(--muted)]">
                  {tr("Giới hạn model được phép (tùy chọn)", "Restrict allowed models (optional)")}
                </p>
                <div className="flex flex-wrap gap-x-5 gap-y-2">
                  {enabledModels.map((m) => (
                    <label key={m.id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={allowedModels.includes(m.id)}
                        onChange={(e) =>
                          setAllowedModels((curr) =>
                            e.target.checked ? [...curr, m.id] : curr.filter((x) => x !== m.id),
                          )
                        }
                      />
                      {m.display_name || m.model_name}
                    </label>
                  ))}
                </div>
              </div>

              <div className="space-y-1 border-t border-[var(--line)] pt-3">
                <p className="text-xs font-medium text-[var(--muted)]">
                  {tr("Model dự phòng ưu tiên khi lỗi (tùy chọn)", "Explicit priority fallback models (optional)")}
                </p>
                <div className="flex flex-wrap gap-x-5 gap-y-2">
                  {enabledModels.map((m) => (
                    <label key={m.id} className="flex items-center gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={explicitFallbacks.includes(m.id)}
                        onChange={(e) =>
                          setExplicitFallbacks((curr) =>
                            e.target.checked ? [...curr, m.id] : curr.filter((x) => x !== m.id),
                          )
                        }
                      />
                      {m.display_name || m.model_name}
                    </label>
                  ))}
                </div>
              </div>
            </fieldset>

            {/* Fallback Error Triggers */}
            <fieldset className="space-y-2 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("Thử model dự phòng khi gặp lỗi", "Try fallback models on errors")}
              </legend>
              <div className="flex flex-wrap gap-x-5 gap-y-2">
                {fallbackErrors.map((item) => (
                  <label key={item.id} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={fallbackOn.includes(item.id)}
                      onChange={(event) =>
                        setFallbackOn((current) =>
                          event.target.checked
                            ? [...current, item.id]
                            : current.filter((id) => id !== item.id),
                        )
                      }
                    />
                    {item.label}
                  </label>
                ))}
              </div>
            </fieldset>

            {/* Response Cache */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3" disabled={!appId}>
              <legend className="px-1 text-sm font-semibold">
                {tr("Cache phản hồi Gateway", "Gateway response cache")}
              </legend>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input
                  type="checkbox"
                  checked={cacheActive}
                  onChange={(event) => setCacheEnabled(event.target.checked)}
                />
                {tr("Bật cache cho ứng dụng", "Enable response cache for this application")}
              </label>
              {cacheActive && (
                <div className={groupFields}>
                  <label className={labelCls}>
                    {tr("Loại dữ liệu được phép", "Allowed data classification")}
                    <select
                      className={input}
                      value={cacheData ?? ""}
                      required
                      onChange={(event) =>
                        setCacheData(
                          (event.target.value as ResponseCachePolicy["data_classification"]) || null,
                        )
                      }
                    >
                      <option value="">{tr("Chọn loại dữ liệu", "Choose a data type")}</option>
                      <option value="synthetic">{tr("Dữ liệu tổng hợp", "Synthetic data")}</option>
                      <option value="internal_non_sensitive">
                        {tr("Nội bộ không nhạy cảm", "Non-sensitive internal")}
                      </option>
                    </select>
                  </label>
                  <label className={labelCls}>
                    {tr("TTL (giây)", "TTL (seconds)")}
                    <input
                      className={input}
                      type="number"
                      min="1"
                      max="86400"
                      step="1"
                      required
                      value={cacheTtl}
                      onChange={(event) => setCacheTtl(event.target.value)}
                    />
                  </label>
                </div>
              )}
            </fieldset>
          </fieldset>

          <ErrorNote message={error} />
          <div className="flex justify-end gap-2">
            <button className={btnGhost} type="button" onClick={onCancel} disabled={busy}>
              {tr("Hủy", "Cancel")}
            </button>
            <button className={btnPrimary} type="submit" disabled={busy}>
              {busy ? tr("Đang lưu…", "Saving…") : tr("Lưu phiên bản", "Save version")}
            </button>
          </div>
        </form>
      )}
    </Card>
  );
}
