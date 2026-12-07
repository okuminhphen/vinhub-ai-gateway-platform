"use client";

import { useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import { difficulties, fallbackErrors, f03Api, messageOf, type CatalogModel, type Difficulty, type FallbackError,
  type PolicyInput, type PolicyVersion, type ResponseCachePolicy, type RoutingRule, type RuntimeLimits } from "@/lib/f03Api";
import { constraintErrors, constraintsForSave, initialConstraintFields, rulesForSave } from "@/lib/policyEditor";
import { tr } from "@/lib/i18n";

type Option = { id: string; name: string };
const label = "grid gap-1 text-sm font-medium";
const groupFields = "grid gap-3 sm:grid-cols-2";

function ModelSelect({ value, options, onChange, required = false, labelText }: {
  value: string; options: Option[]; onChange: (value: string) => void; required?: boolean; labelText: string;
}) {
  const isKnown = options.some((option) => option.id === value);
  return <select aria-label={labelText} className={input} value={value} required={required}
    onChange={(event) => onChange(event.target.value)}>
    <option value="">{tr("Chọn model", "Choose a model")}</option>
    {!isKnown && value && <option value={value}>{value}{" "}{tr("· Không khả dụng", "· Unavailable")}</option>}
    {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
  </select>;
}

function Fallbacks({ items, options, onChange }: { items: string[]; options: Option[]; onChange: (items: string[]) => void }) {
  return <div className="space-y-2">
    {items.map((value, index) => <div key={index} className="flex gap-2">
      <ModelSelect options={options.filter((option) => option.id === value || !items.includes(option.id))}
        required labelText={tr(`Model dự phòng ${index + 1}`, `Fallback model ${index + 1}`)} value={value}
        onChange={(next) => onChange(items.map((item, i) => i === index ? next : item))} />
      <button className={btnGhost} type="button" aria-label={tr(`Bỏ dự phòng ${index + 1}`, `Remove fallback ${index + 1}`)}
        onClick={() => onChange(items.filter((_, i) => i !== index))}>{tr("Bỏ", "Remove")}</button>
    </div>)}
    <button className={btnGhost} type="button" disabled={items.length >= options.length || items.includes("")}
      onClick={() => onChange([...items, ""])}>{tr("Thêm dự phòng", "Add fallback")}</button>
  </div>;
}

export function PolicyEditor({ existing, models, apps, runtimeLimits, onSaved, onCancel }: {
  existing: PolicyVersion | null; models: CatalogModel[]; apps: Application[]; runtimeLimits: RuntimeLimits;
  onSaved: (policy: PolicyVersion) => Promise<void>; onCancel: () => void;
}) {
  const [routes, setRoutes] = useState<RoutingRule[]>(() => difficulties.map((difficulty) =>
    existing?.rules.find((rule) => rule.task_type === "default" && rule.difficulty === difficulty)
    ?? { task_type: "default", difficulty, primary_model: "", fallback_models: [] }));
  const savedConstraints = existing?.constraints ?? null;
  const [constraints, setConstraints] = useState(() => initialConstraintFields(savedConstraints, runtimeLimits));
  const invalid = constraintErrors(constraints, runtimeLimits, savedConstraints, tr("vi", "en") === "en");
  const legacyGroups = [...new Set(existing?.rules.filter((rule) => rule.task_type !== "default")
    .map((rule) => rule.task_type))];
  const [removeLegacyGroups, setRemoveLegacyGroups] = useState(false);
  const [removeQualityFloor, setRemoveQualityFloor] = useState(false);
  const savedQualityFloor = savedConstraints?.quality_floor ?? null;
  const [exhausted, setExhausted] = useState<PolicyInput["on_exhausted"]>(existing?.on_exhausted ?? "error");
  const [globalFallback, setGlobalFallback] = useState(existing?.global_fallback_models ?? []);
  const [fallbackOn, setFallbackOn] = useState<FallbackError[]>(
    () => existing?.fallback_on ?? fallbackErrors.filter((item) => item.id !== "auth").map((item) => item.id));
  const [appId, setAppId] = useState(existing?.application_id ?? "");
  const [cacheEnabled, setCacheEnabled] = useState(existing?.response_cache?.enabled ?? false);
  const [cacheTtl, setCacheTtl] = useState(String(existing?.response_cache?.ttl_seconds ?? 300));
  const [cacheData, setCacheData] = useState<ResponseCachePolicy["data_classification"]>(
    existing?.response_cache?.data_classification ?? null,
  );
  const cacheActive = !!appId && cacheEnabled;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const options = models.filter((model) => model.enabled).map((model) => ({ id: model.id, name: model.model_name }));

  function updateRoute(difficulty: Difficulty, change: Partial<Pick<RoutingRule, "primary_model" | "fallback_models">>) {
    setRoutes((current) => current.map((route) => route.difficulty === difficulty ? { ...route, ...change } : route));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    if (invalid.budget || invalid.latency) {
      setError(tr("Giảm các ràng buộc vượt giới hạn server trước khi lưu bản nháp.", "Lower constraints that exceed server limits before saving the draft."));
      return;
    }
    if (!fallbackOn.length) {
      setError(tr("Chọn ít nhất một loại lỗi được thử model dự phòng.", "Choose at least one error type that triggers the fallback model."));
      return;
    }
    const values: Omit<PolicyInput, "application_id"> = {
      name: text("name"),
      rules: rulesForSave(routes, existing?.rules ?? [], removeLegacyGroups),
      uncertain_difficulty: text("uncertain_difficulty") as Difficulty,
      on_exhausted: exhausted,
      global_fallback_models: exhausted === "global_fallback" ? globalFallback : [],
      fallback_on: fallbackOn,
      injection_action: (text("injection_action") || "flag") as NonNullable<PolicyInput["injection_action"]>,
      response_cache: {
        enabled: cacheActive,
        ttl_seconds: cacheActive ? Number(cacheTtl) : (existing?.response_cache?.ttl_seconds ?? 300),
        data_classification: cacheActive ? cacheData : (existing?.response_cache?.data_classification ?? null),
      },
      constraints: constraintsForSave(constraints, savedConstraints, removeQualityFloor),
    };
    setBusy(true);
    setError("");
    try {
      const policy = existing ? await f03Api.editPolicy(existing.id, values)
        : await f03Api.addPolicy({ ...values, application_id: appId || null });
      await onSaved(policy);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return <Card>
    <h2 className="mb-4 font-semibold">{existing ? tr("Tạo phiên bản mới", "Create new version") : tr("Tạo policy", "Create policy")}</h2>
    <form onSubmit={submit} className="space-y-4">
      <fieldset disabled={busy} className="space-y-5">
        <div className={groupFields}>
          <label className={label}>{tr("Tên policy", "Policy name")}<input className={input} name="name" maxLength={200} required defaultValue={existing?.name} /></label>
          <label className={label}>{tr("Phạm vi", "Scope")}<select className={input} name="application_id" value={appId} disabled={!!existing}
            onChange={(event) => {
              setAppId(event.target.value);
              setCacheEnabled(false);
              setCacheTtl("300");
              setCacheData(null);
            }}>
            <option value="">{tr("Toàn hệ thống", "Whole system")}</option>
            {apps.map((app) => <option key={app.id} value={app.id}>{app.name}</option>)}
          </select></label>
        </div>
        <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3" disabled={!appId}
          aria-describedby="response-cache-help">
          <legend className="px-1 text-sm font-semibold">{tr("Cache phản hồi Gateway", "Gateway response cache")}</legend>
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={cacheActive} onChange={(event) => setCacheEnabled(event.target.checked)} />
            {tr("Bật cache cho ứng dụng", "Enable cache for applications")}{" "}
          </label>
          <p id="response-cache-help" className="text-xs text-[var(--muted)]">
            {appId ? tr("Áp dụng sau khi phiên bản policy được kiểm thử và kích hoạt.", "Applies after the policy version is tested and activated.")
              : tr("Chọn một ứng dụng để cấu hình cache.", "Choose an application to configure caching.")}
          </p>
          {cacheActive && <div className={groupFields}>
            <label className={label}>{tr("Loại dữ liệu được phép", "Allowed data types")}{" "}
              <select className={input} value={cacheData ?? ""} required
                onChange={(event) => setCacheData(event.target.value as ResponseCachePolicy["data_classification"] || null)}>
                <option value="">{tr("Chọn loại dữ liệu", "Choose a data type")}</option>
                <option value="synthetic">{tr("Dữ liệu tổng hợp", "Synthetic data")}</option>
                <option value="internal_non_sensitive">{tr("Nội bộ không nhạy cảm", "Non-sensitive internal")}</option>
              </select>
            </label>
            <label className={label}>{tr("TTL (giây)", "TTL (seconds)")}{" "}
              <input className={input} type="number" min="1" max="86400" step="1" required value={cacheTtl}
                onChange={(event) => setCacheTtl(event.target.value)} aria-describedby="response-cache-ttl-help" />
              <span id="response-cache-ttl-help" className="text-xs font-normal text-[var(--muted)]">
                {tr("Mặc định 300 giây. Tối đa 86.400 giây.", "Default 300 seconds. Maximum 86,400 seconds.")}{" "}
              </span>
            </label>
          </div>}
        </fieldset>
        <fieldset className="space-y-4 rounded-md border border-[var(--line)] p-3">
          <legend className="px-1 text-sm font-semibold">{tr("Tuyến mặc định theo độ khó", "Default routes by difficulty")}</legend>
          {legacyGroups.length > 0 && <div className="space-y-2 text-sm text-[var(--muted)]">
            <p role="status">{tr("Policy này có", "This policy has")}{" "}{legacyGroups.length}{" "}{tr("nhóm tác vụ cũ,", "legacy task groups,")}{" "}{removeLegacyGroups
              ? tr("lưu sẽ bỏ các nhóm này.", "saving will remove them.") : tr("lưu sẽ giữ nguyên.", "saving will keep them.")}</p>
            <ul className="flex flex-wrap gap-2" aria-label={tr("Tên nhóm tác vụ cũ", "Legacy task group names")}>
              {legacyGroups.map((name) => <li key={name} className="max-w-full break-all rounded bg-[var(--soft)] px-2 py-1">
                <code>{name}</code>
              </li>)}
            </ul>
            <button className={btnGhost} type="button" onClick={() => setRemoveLegacyGroups(!removeLegacyGroups)}>
              {removeLegacyGroups ? tr("Giữ các nhóm tác vụ cũ", "Keep legacy task groups") : tr("Bỏ các nhóm tác vụ cũ", "Remove legacy task groups")}
            </button>
          </div>}
          {routes.map((rule) =>
            <div key={rule.difficulty} className="grid gap-2 border-t border-[var(--line)] pt-3 sm:grid-cols-[5rem_1fr_1fr]">
              <strong className="capitalize">{rule.difficulty}</strong>
              <div className="space-y-1"><p className="text-xs text-[var(--muted)]">{tr("Model chính", "Primary model")}</p>
                <ModelSelect labelText={tr(`Model chính ${rule.difficulty}`, `Primary model ${rule.difficulty}`)} value={rule.primary_model}
                  options={options.filter((option) => !rule.fallback_models.includes(option.id))} required
                  onChange={(primary_model) => updateRoute(rule.difficulty, { primary_model })} /></div>
              <div className="space-y-1"><p className="text-xs text-[var(--muted)]">{tr("Dự phòng theo thứ tự", "Fallbacks in order")}</p>
                <Fallbacks items={rule.fallback_models} options={options.filter((option) => option.id !== rule.primary_model)}
                  onChange={(fallback_models) => updateRoute(rule.difficulty, { fallback_models })} /></div>
            </div>)}
        </fieldset>
        <fieldset className="space-y-2 rounded-md border border-[var(--line)] p-3">
          <legend className="px-1 text-sm font-semibold">{tr("Thử model dự phòng khi gặp lỗi", "Try fallback models on errors")}</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {fallbackErrors.map((item) => <label key={item.id} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={fallbackOn.includes(item.id)}
                onChange={(event) => setFallbackOn((current) => event.target.checked
                  ? [...current, item.id] : current.filter((id) => id !== item.id))} />
              {item.label}
            </label>)}
          </div>
          <p className="text-xs text-[var(--muted)]">{tr("HTTP 401/403 từ provider chỉ thử model dự phòng khi được chọn ở trên. Lỗi request (400) và lỗi nội dung kết thúc request.", "Provider HTTP 401/403 only triggers fallback when selected above. Request errors (400) and content errors end the request.")}</p>
        </fieldset>
        <div className={groupFields}>
          <div>
            <label className={label}>{tr("Trần chi phí (USD/request)", "Cost ceiling (USD/request)")}{" "}
              <input className={input} name="budget" type="number" min="0" step="any" value={constraints.budget}
                aria-invalid={!!invalid.budget} aria-describedby={invalid.budget ? "runtime-limits budget-error" : "runtime-limits"}
                onChange={(event) => setConstraints({ ...constraints, budget: event.target.value })} />
            </label>
            {invalid.budget && <p id="budget-error" role="alert" className="mt-1 text-xs text-[var(--error)]">{invalid.budget}</p>}
          </div>
          <div>
            <label className={label}>{tr("Giới hạn độ trễ (ms)", "Latency limit (ms)")}{" "}
              <input className={input} name="latency" type="number" min="1" step="1" value={constraints.latency}
                aria-invalid={!!invalid.latency} aria-describedby={invalid.latency ? "runtime-limits latency-error" : "runtime-limits"}
                onChange={(event) => setConstraints({ ...constraints, latency: event.target.value })} />
            </label>
            {invalid.latency && <p id="latency-error" role="alert" className="mt-1 text-xs text-[var(--error)]">{invalid.latency}</p>}
          </div>
          <p id="runtime-limits" className="text-xs text-[var(--muted)] sm:col-span-2">
            {tr("Tối đa theo cấu hình server:", "Server maximum:")}{" "}{runtimeLimits.max_cost_usd}{" "}{tr("USD và", "USD and")}{" "}{runtimeLimits.request_timeout_ms}{" "}{tr("ms. Để trống thì dùng mức này.", "ms. Leave blank to use this limit.")}{" "}
          </p>
          <div className="space-y-2">
            <label className={label}>{tr("Ngưỡng chất lượng", "Quality threshold")}{" "}
              <input className={input} type="number" value={removeQualityFloor ? "" : (savedQualityFloor ?? "")} disabled
                aria-describedby="quality-floor-help" />
              <span id="quality-floor-help" className="text-xs font-normal text-[var(--muted)]">{tr("Chưa hỗ trợ, cần nguồn chất lượng F05.", "Not supported yet; needs a quality source from F05.")}</span>
            </label>
            {savedQualityFloor !== null && <>
              {removeQualityFloor && <p role="status" className="text-xs text-[var(--muted)]">{tr("Lưu sẽ bỏ ngưỡng chất lượng cũ.", "Saving will remove the old quality threshold.")}</p>}
              <button className={btnGhost} type="button" onClick={() => setRemoveQualityFloor(!removeQualityFloor)}>
                {removeQualityFloor ? tr("Giữ ngưỡng", "Keep threshold") : tr("Bỏ ngưỡng", "Remove threshold")}
              </button>
            </>}
          </div>
          <label className={`${label} self-start`}>{tr("Độ khó khi classifier thiếu tín hiệu", "Difficulty when the classifier lacks signal")}<select className={input} name="uncertain_difficulty" defaultValue={existing?.uncertain_difficulty ?? "medium"}>
            {difficulties.map((difficulty) => <option key={difficulty} value={difficulty}>{difficulty}</option>)}
          </select></label>
          <label className={label}>{tr("Khi phát hiện prompt injection", "When prompt injection is detected")}<select className={input} name="injection_action" defaultValue={existing?.injection_action ?? "flag"}>
            <option value="flag">{tr("Gắn cờ quan sát (flag)", "Flag for review (flag)")}</option>
            <option value="block">{tr("Chặn yêu cầu (block)", "Block the request (block)")}</option>
          </select>
            <span className="text-xs font-normal text-[var(--muted)]">{tr("Chọn", "Choosing")}{" "}<code>block</code>{" "}{tr("sẽ từ chối request nghi chèn lệnh với mã", "rejects suspected injection requests with code")}{" "}<code>SAFETY_BLOCKED</code>{tr(". Đổi lựa chọn này sẽ tạo phiên bản mới và phải chạy lại hồi quy F05.", ". Changing this creates a new version and requires rerunning the F05 regression.")}</span>
          </label>
          <label className={label}>{tr("Khi hết ứng viên", "When candidates run out")}<select className={input} value={exhausted}
            onChange={(event) => setExhausted(event.target.value as PolicyInput["on_exhausted"])}>
            <option value="error">{tr("Trả lỗi", "Return an error")}</option><option value="global_fallback">{tr("Thử dự phòng chung", "Try the shared fallback")}</option>
          </select></label>
          {exhausted === "global_fallback" &&
            <Fallbacks items={globalFallback} options={options} onChange={setGlobalFallback} />}
        </div>
      </fieldset>
      <ErrorNote message={error} />
      <div className="flex justify-end gap-2">
        <button className={btnGhost} type="button" disabled={busy} onClick={onCancel}>{tr("Hủy", "Cancel")}</button>
        <button className={btnPrimary} type="submit" disabled={busy || !options.length}>{tr("Lưu bản nháp", "Save draft")}</button>
      </div>
    </form>
  </Card>;
}
