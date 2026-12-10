"use client";

import { useId, useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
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
  type RuntimeLimits,
  type SmartRoutingObjective,
} from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { initialRoutingConstraintFields, routingConstraintErrors, routingConstraintsForSave } from "@/lib/policyEditor";

const labelCls = "grid gap-1 text-sm font-medium";
const groupFields = "grid gap-3 sm:grid-cols-2";

const STRATEGY_DEFAULTS: Record<RoutingStrategy, [number, number, number]> = {
  balanced: [0.7, 0.2, 0.1],
  cost_optimized: [0.3, 0.55, 0.15],
  quality_optimized: [0.75, 0.15, 0.1],
  latency_optimized: [0.3, 0.15, 0.55],
  custom: [0.7, 0.2, 0.1],
};

export function RoutingPolicyEditor({
  existing,
  existingPolicies,
  models,
  runtimeLimits,
  onSaved,
  onCancel,
}: {
  existing: PolicyVersion | null;
  existingPolicies: PolicyVersion[];
  models: CatalogModel[];
  runtimeLimits: RuntimeLimits;
  onSaved: (policy: PolicyVersion) => Promise<void>;
  onCancel: () => void;
}) {
  const initSr = existing?.smart_routing;
  const [name, setName] = useState(existing?.name ?? "");
  const [strategy, setStrategy] = useState<RoutingStrategy>(initSr?.strategy ?? "balanced");
  const [wSuit, setWSuit] = useState(String(initSr?.suitability_weight ?? 0.7));
  const [wCost, setWCost] = useState(String(initSr?.cost_weight ?? 0.2));
  const [wLat, setWLat] = useState(String(initSr?.latency_weight ?? 0.1));
  const [allowedModels, setAllowedModels] = useState<string[]>(initSr?.allowed_model_ids ?? []);
  const [maxEstCost, setMaxEstCost] = useState(initSr?.max_estimated_cost_usd ?? "");
  const [minProb, setMinProb] = useState(
    initSr?.min_selection_probability != null ? String(initSr.min_selection_probability) : "",
  );
  const [fallbackOn, setFallbackOn] = useState<FallbackError[]>(
    // Cùng mặc định với backend (FALLBACK_ERRORS): cả lỗi xác thực, vì mỗi hãng một key, một key hỏng không nên chặn cả request.
    () => existing?.fallback_on ?? fallbackErrors.map((item) => item.id),
  );
  const [cacheEnabled, setCacheEnabled] = useState(existing?.response_cache?.enabled ?? false);
  const [cacheTtl, setCacheTtl] = useState(String(existing?.response_cache?.ttl_seconds ?? 300));
  const [cacheData, setCacheData] = useState<ResponseCachePolicy["data_classification"]>(
    existing?.response_cache?.data_classification ?? null,
  );
  const [cloneSourceId, setCloneSourceId] = useState("");
  const [constraints, setConstraints] = useState(() => initialRoutingConstraintFields(existing?.constraints));
  const limitsId = useId();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const enabledModels = models.filter((model) => model.enabled);
  const cacheActive = cacheEnabled;
  const savedConstraints = existing?.constraints ?? existingPolicies.find((policy) => policy.id === cloneSourceId)?.constraints;
  const limitErrors = routingConstraintErrors(constraints, runtimeLimits, existing?.constraints);
  const invalidLimits = Object.values(limitErrors).some(Boolean);
  const constraintInputs = [
    {
      key: "inputLimit", name: "max_input_tokens", min: 128, step: "1", ceiling: runtimeLimits.max_input_tokens,
      label: tr("Trần input (byte)", "Input limit (bytes)"),
      hint: tr("Ước lượng bảo thủ theo byte UTF-8, gồm phần đóng gói tin nhắn.",
               "Conservative UTF-8 byte estimate including message framing."),
      invalid: tr("Nhập số nguyên từ 128 byte.", "Enter a whole number of at least 128 bytes."),
      above: tr(`Tối đa ${runtimeLimits.max_input_tokens} byte.`, `Maximum ${runtimeLimits.max_input_tokens} bytes.`),
    },
    {
      key: "budget", name: "max_cost_per_request_usd", min: 0, step: "any", ceiling: runtimeLimits.max_cost_usd,
      label: tr("Trần chi phí (USD/request)", "Cost limit (USD/request)"),
      hint: tr("Với prompt dài, trần thấp có thể loại model đắt hoặc khiến request hết tuyến.",
               "For long prompts, a low limit can exclude expensive models or leave no route."),
      invalid: tr("Nhập số thập phân lớn hơn 0 USD.", "Enter a decimal greater than 0 USD."),
      above: tr(`Tối đa ${runtimeLimits.max_cost_usd} USD/request.`, `Maximum ${runtimeLimits.max_cost_usd} USD/request.`),
    },
    {
      key: "latency", name: "max_latency_ms", min: 1, step: "1", ceiling: runtimeLimits.request_timeout_ms,
      label: tr("Trần độ trễ (ms)", "Latency limit (ms)"),
      hint: tr("Áp dụng cho toàn bộ request.", "Applies to the entire request."),
      invalid: tr("Nhập số nguyên lớn hơn 0 ms.", "Enter a whole number greater than 0 ms."),
      above: tr(`Tối đa ${runtimeLimits.request_timeout_ms} ms.`, `Maximum ${runtimeLimits.request_timeout_ms} ms.`),
    },
  ] as const;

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
    setConstraints(initialRoutingConstraintFields(source?.constraints));
    if (!source) return;
    if (source.smart_routing) {
      setStrategy(source.smart_routing.strategy);
      setWSuit(String(source.smart_routing.suitability_weight));
      setWCost(String(source.smart_routing.cost_weight));
      setWLat(String(source.smart_routing.latency_weight));
      setAllowedModels([...source.smart_routing.allowed_model_ids]);
      setMaxEstCost(source.smart_routing.max_estimated_cost_usd ?? "");
      setMinProb(
        source.smart_routing.min_selection_probability != null
          ? String(source.smart_routing.min_selection_probability)
          : "",
      );
    }
    setFallbackOn(source.fallback_on.length ? [...source.fallback_on] : fallbackErrors.map((item) => item.id));
    setCacheEnabled(Boolean(source.response_cache?.enabled));
    setCacheTtl(String(source.response_cache?.ttl_seconds ?? 300));
    setCacheData(source.response_cache?.data_classification ?? null);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (invalidLimits) return;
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
      setError(tr("Ngưỡng P tối thiểu phải nằm trong [0, 1].", "Min P threshold must be between 0 and 1."));
      return;
    }

    const smartRouting: SmartRoutingObjective = {
      strategy,
      suitability_weight: Number(wSuit) || 0.7,
      cost_weight: Number(wCost) || 0.2,
      latency_weight: Number(wLat) || 0.1,
      allowed_model_ids: allowedModels,
      allowed_provider_ids: [],
      max_estimated_cost_usd: maxEstCost.trim() || null,
      min_selection_probability: parsedMinProb,
      explicit_fallback_models: [],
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
      constraints: routingConstraintsForSave(constraints),
    };

    setBusy(true);
    setError("");
    try {
      const saved = existing
        ? await f03Api.editPolicy(existing.id, values)
        : await f03Api.addPolicy({ ...values, application_id: null, scope: "shared" });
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
            ? tr("Tạo phiên bản Routing Policy mới", "Create new Routing Policy version")
            : tr("Tạo Routing Policy dùng chung", "Create shared Routing Policy")}
        </h2>
        <p className="text-xs text-[var(--muted)]">
          {tr(
            "Router IRT ước lượng xác suất từng model trả lời đúng prompt rồi cân với giá theo chiến lược của policy.",
            "The IRT router estimates each model's chance of answering the prompt correctly, then weighs it against price by the policy's strategy.",
          )}
        </p>
      </div>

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
              {tr("Chiến lược định tuyến (router IRT)", "Routing strategy (IRT router)")}
            </legend>
            <div className={groupFields}>
              <label className={labelCls}>
                {tr("Chiến lược tối ưu", "Routing strategy")}
                <select
                  className={input}
                  value={strategy}
                  onChange={(event) => selectStrategy(event.target.value as RoutingStrategy)}
                >
                  <option value="balanced">{tr("Cân bằng (Balanced · can_bang)", "Balanced (can_bang)")}</option>
                  <option value="cost_optimized">{tr("Ưu tiên chi phí (Cost-oriented · tiet_kiem)", "Cost-oriented (tiet_kiem)")}</option>
                  <option value="quality_optimized">{tr("Ưu tiên chất lượng (Quality-oriented · dam_bao)", "Quality-oriented (dam_bao)")}</option>
                  <option value="latency_optimized">{tr("Ưu tiên độ trễ thấp (router IRT dùng can_bang)", "Latency-oriented (IRT router uses can_bang)")}</option>
                  <option value="custom">{tr("Trọng số tùy chỉnh (router IRT dùng can_bang)", "Custom weights (IRT router uses can_bang)")}</option>
                </select>
              </label>

              <label className={labelCls}>
                {tr("Ngưỡng P trả lời đúng tối thiểu τ (0–1, tùy chọn)", "Min P(correct) threshold τ (0–1, optional)")}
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

            <div className="space-y-1">
              <label className={labelCls} htmlFor={`${limitsId}-jev-cost`}>
                {tr("Chi phí ước lượng tối đa mỗi request (USD)", "Max estimated request cost (USD)")}
              </label>
              <input
                id={`${limitsId}-jev-cost`}
                className={`w-full ${input}`}
                type="number"
                min="0"
                step="any"
                value={maxEstCost}
                placeholder="0.02"
                aria-describedby={`${limitsId}-jev-cost-hint`}
                onChange={(event) => setMaxEstCost(event.target.value)}
              />
              <p id={`${limitsId}-jev-cost-hint`} className="text-xs text-[var(--muted)]">
                {tr(
                  "Router dùng mức này để lọc model khi chọn. Để trống thì chỉ áp dụng trần chi phí ở mục Giới hạn request.",
                  "The router uses this amount to filter candidate models. Leave it blank to apply only the cost limit under Request limits.",
                )}
              </p>
            </div>
          </fieldset>

          <fieldset className="min-w-0 space-y-3 rounded-md border border-[var(--line)] p-3">
            <legend className="px-1 text-sm font-semibold">{tr("Giới hạn request", "Request limits")}</legend>
            <p className="text-xs text-[var(--muted)]">
              {tr("Để trống để dùng mức giới hạn server hiển thị trong ô.", "Leave blank to use the server limit shown in the field.")}
            </p>
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
              {constraintInputs.map(({ key, name, min, step, ceiling, label, hint, invalid, above }) => {
                const inputId = `${limitsId}-${key}`;
                const issue = limitErrors[key];
                return (
                  <div className="min-w-0 space-y-1" key={key}>
                    <label className={labelCls} htmlFor={inputId}>{label}</label>
                    <input
                      id={inputId}
                      className={`w-full ${input}`}
                      name={name}
                      type="number"
                      min={min}
                      step={step}
                      value={constraints[key]}
                      placeholder={String(ceiling)}
                      aria-invalid={Boolean(issue)}
                      aria-describedby={`${inputId}-hint${issue ? ` ${inputId}-error` : ""}`}
                      onChange={(event) => setConstraints({ ...constraints, [key]: event.target.value })}
                    />
                    <p id={`${inputId}-hint`} className="text-xs text-[var(--muted)]">{hint}</p>
                    {issue && (
                      <p id={`${inputId}-error`} className="text-sm text-[var(--error)]" role="alert">
                        {issue === "above_server" ? above : invalid}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
            {savedConstraints?.quality_floor != null && (
              <p className="rounded-md bg-[var(--soft)] p-2 text-sm text-[var(--ink)]">
                {tr(
                  `Ngưỡng chất lượng ${savedConstraints.quality_floor} sẽ bị gỡ khi lưu vì router chưa có nguồn chấm chất lượng.`,
                  `Quality floor ${savedConstraints.quality_floor} will be removed on save because the router has no quality data source.`,
                )}
              </p>
            )}
          </fieldset>

          {/* Unified Model Pool (Jev scores & ranks primary + fallback automatically) */}
          <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
            <legend className="px-1 text-sm font-semibold">
              {tr("Models tham gia định tuyến (router tự chọn model chính & dự phòng)", "Models in Policy (the router picks primary & fallbacks)")}
            </legend>
            <p className="text-xs text-[var(--muted)]">
              {tr(
                "Tích các model được dùng cho policy này (để trống = dùng tất cả model đang bật). Router IRT tự chọn model chính và xếp các model còn lại làm dự phòng khi gặp lỗi.",
                "Tick the models allowed in this policy (leave empty to dynamically use all enabled models). The IRT router picks the primary model and orders the rest as the fallback chain on error.",
              )}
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
          <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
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
          <button className={btnPrimary} type="submit" disabled={busy || invalidLimits}>
            {busy ? tr("Đang lưu…", "Saving…") : tr("Lưu bản nháp", "Save draft")}
          </button>
        </div>
      </form>
    </Card>
  );
}
