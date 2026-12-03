"use client";

import { useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import { difficulties, fallbackErrors, f03Api, messageOf, type CatalogModel, type Difficulty, type FallbackError,
  type PolicyInput, type PolicyVersion, type ResponseCachePolicy, type RoutingRule } from "@/lib/f03Api";

type Option = { id: string; name: string };
const label = "grid gap-1 text-sm font-medium";
const groupFields = "grid gap-3 sm:grid-cols-2";

function ModelSelect({ value, options, onChange, required = false, labelText }: {
  value: string; options: Option[]; onChange: (value: string) => void; required?: boolean; labelText: string;
}) {
  const isKnown = options.some((option) => option.id === value);
  return <select aria-label={labelText} className={input} value={value} required={required}
    onChange={(event) => onChange(event.target.value)}>
    <option value="">Chọn model</option>
    {!isKnown && value && <option value={value}>{value} · Không khả dụng</option>}
    {options.map((option) => <option key={option.id} value={option.id}>{option.name}</option>)}
  </select>;
}

function Fallbacks({ items, options, onChange }: { items: string[]; options: Option[]; onChange: (items: string[]) => void }) {
  return <div className="space-y-2">
    {items.map((value, index) => <div key={index} className="flex gap-2">
      <ModelSelect options={options.filter((option) => option.id === value || !items.includes(option.id))}
        required labelText={`Model dự phòng ${index + 1}`} value={value}
        onChange={(next) => onChange(items.map((item, i) => i === index ? next : item))} />
      <button className={btnGhost} type="button" aria-label={`Bỏ dự phòng ${index + 1}`}
        onClick={() => onChange(items.filter((_, i) => i !== index))}>Bỏ</button>
    </div>)}
    <button className={btnGhost} type="button" disabled={items.length >= options.length || items.includes("")}
      onClick={() => onChange([...items, ""])}>Thêm dự phòng</button>
  </div>;
}

type TaskRoutes = { key: number; name: string; routes: RoutingRule[] };
const emptyRoutes = (): RoutingRule[] => difficulties.map((difficulty) => ({
  task_type: "", difficulty, primary_model: "", fallback_models: [],
}));

function groupsFor(existing: PolicyVersion | null): TaskRoutes[] {
  if (!existing) return [{ key: 0, name: "default", routes: emptyRoutes() }];
  return [...new Set(existing.rules.map((route) => route.task_type))].map((name, key) => ({
    key, name, routes: emptyRoutes().map((route) =>
      existing.rules.find((item) => item.task_type === name && item.difficulty === route.difficulty) ?? route),
  }));
}

export function PolicyEditor({ existing, models, apps, onSaved, onCancel }: {
  existing: PolicyVersion | null; models: CatalogModel[]; apps: Application[];
  onSaved: (policy: PolicyVersion) => Promise<void>; onCancel: () => void;
}) {
  const [groups, setGroups] = useState(() => groupsFor(existing));
  const [exhausted, setExhausted] = useState<PolicyInput["on_exhausted"]>(existing?.on_exhausted ?? "error");
  const [globalFallback, setGlobalFallback] = useState(existing?.global_fallback_models ?? []);
  const [fallbackOn, setFallbackOn] = useState<FallbackError[]>(
    () => existing?.fallback_on ?? fallbackErrors.map((item) => item.id));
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

  function updateGroup(updated: TaskRoutes) {
    setGroups((current) => current.map((group) => group.key === updated.key ? updated : group));
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const names = groups.map((group) => group.name.trim());
    if (new Set(names).size !== names.length || names.some((name) => !name)) {
      setError("Mỗi nhóm tác vụ cần có tên riêng.");
      return;
    }
    if (!fallbackOn.length) {
      setError("Chọn ít nhất một loại lỗi được thử model dự phòng.");
      return;
    }
    const values: Omit<PolicyInput, "application_id"> = {
      name: text("name"),
      rules: groups.flatMap((group) => group.routes.map((route) => ({ ...route, task_type: group.name.trim() }))),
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
      constraints: {
        max_cost_per_request_usd: text("budget") || null,
        max_latency_ms: text("latency") ? Number(text("latency")) : null,
        quality_floor: existing?.constraints.quality_floor ?? null,
      },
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
    <h2 className="mb-4 font-semibold">{existing ? "Tạo phiên bản mới" : "Tạo policy"}</h2>
    <form onSubmit={submit} className="space-y-4">
      <fieldset disabled={busy} className="space-y-5">
        <div className={groupFields}>
          <label className={label}>Tên policy<input className={input} name="name" maxLength={200} required defaultValue={existing?.name} /></label>
          <label className={label}>Phạm vi<select className={input} name="application_id" value={appId} disabled={!!existing}
            onChange={(event) => {
              setAppId(event.target.value);
              setCacheEnabled(false);
              setCacheTtl("300");
              setCacheData(null);
            }}>
            <option value="">Toàn hệ thống</option>
            {apps.map((app) => <option key={app.id} value={app.id}>{app.name}</option>)}
          </select></label>
        </div>
        <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3" disabled={!appId}
          aria-describedby="response-cache-help">
          <legend className="px-1 text-sm font-semibold">Cache phản hồi Gateway</legend>
          <label className="flex items-center gap-2 text-sm font-medium">
            <input type="checkbox" checked={cacheActive} onChange={(event) => setCacheEnabled(event.target.checked)} />
            Bật cache cho ứng dụng
          </label>
          <p id="response-cache-help" className="text-xs text-[var(--muted)]">
            {appId ? "Áp dụng sau khi phiên bản policy được kiểm thử và kích hoạt."
              : "Chọn một ứng dụng để cấu hình cache."}
          </p>
          {cacheActive && <div className={groupFields}>
            <label className={label}>Loại dữ liệu được phép
              <select className={input} value={cacheData ?? ""} required
                onChange={(event) => setCacheData(event.target.value as ResponseCachePolicy["data_classification"] || null)}>
                <option value="">Chọn loại dữ liệu</option>
                <option value="synthetic">Dữ liệu tổng hợp</option>
                <option value="internal_non_sensitive">Nội bộ không nhạy cảm</option>
              </select>
            </label>
            <label className={label}>TTL (giây)
              <input className={input} type="number" min="1" max="86400" step="1" required value={cacheTtl}
                onChange={(event) => setCacheTtl(event.target.value)} aria-describedby="response-cache-ttl-help" />
              <span id="response-cache-ttl-help" className="text-xs font-normal text-[var(--muted)]">
                Mặc định 300 giây. Tối đa 86.400 giây.
              </span>
            </label>
          </div>}
        </fieldset>
        {groups.map((group) => <fieldset key={group.key} className="space-y-4 rounded-md border border-[var(--line)] p-3">
          <legend className="px-1 text-sm font-semibold">Tuyến theo tác vụ</legend>
          <div className="flex flex-wrap items-end justify-between gap-2">
            <label className={label}>Loại tác vụ<input className={input} maxLength={64} required value={group.name}
              onChange={(event) => updateGroup({ ...group, name: event.target.value })} /></label>
            {groups.length > 1 && <button className={btnGhost} type="button"
              onClick={() => setGroups((current) => current.filter((item) => item.key !== group.key))}>Bỏ nhóm</button>}
          </div>
          {group.routes.map((rule, index) => {
            function update(updated: RoutingRule) {
              updateGroup({ ...group, routes: group.routes.map((item, i) => i === index ? updated : item) });
            }
            return <div key={rule.difficulty} className="grid gap-2 border-t border-[var(--line)] pt-3 sm:grid-cols-[5rem_1fr_1fr]">
              <strong className="capitalize">{rule.difficulty}</strong>
              <div className="space-y-1"><p className="text-xs text-[var(--muted)]">Model chính</p>
                <ModelSelect labelText={`Model chính ${group.name} ${rule.difficulty}`} value={rule.primary_model}
                  options={options.filter((option) => !rule.fallback_models.includes(option.id))} required
                  onChange={(primary_model) => update({ ...rule, primary_model })} /></div>
              <div className="space-y-1"><p className="text-xs text-[var(--muted)]">Dự phòng theo thứ tự</p>
                <Fallbacks items={rule.fallback_models} options={options.filter((option) => option.id !== rule.primary_model)}
                  onChange={(fallback_models) => update({ ...rule, fallback_models })} /></div>
            </div>;
          })}
        </fieldset>)}
        <button className={btnGhost} type="button" onClick={() => setGroups((current) =>
          [...current, { key: Math.max(...current.map((group) => group.key)) + 1, name: "", routes: emptyRoutes() }])}>Thêm nhóm tác vụ</button>
        <fieldset className="space-y-2 rounded-md border border-[var(--line)] p-3">
          <legend className="px-1 text-sm font-semibold">Thử model dự phòng khi gặp lỗi</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            {fallbackErrors.map((item) => <label key={item.id} className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={fallbackOn.includes(item.id)}
                onChange={(event) => setFallbackOn((current) => event.target.checked
                  ? [...current, item.id] : current.filter((id) => id !== item.id))} />
              {item.label}
            </label>)}
          </div>
          <p className="text-xs text-[var(--muted)]">HTTP 401/403 từ provider chỉ thử model dự phòng khi được chọn ở trên. Lỗi request (400) và lỗi nội dung kết thúc request.</p>
        </fieldset>
        <div className={groupFields}>
          <label className={label}>Trần chi phí (USD/request)<input className={input} name="budget" type="number" min="0" step="any" defaultValue={existing?.constraints.max_cost_per_request_usd ?? ""} /></label>
          <label className={label}>Giới hạn độ trễ (ms)<input className={input} name="latency" type="number" min="1" step="1" defaultValue={existing?.constraints.max_latency_ms ?? ""} /></label>
          <label className={label}>Độ khó khi classifier thiếu tín hiệu<select className={input} name="uncertain_difficulty" defaultValue={existing?.uncertain_difficulty ?? "medium"}>
            {difficulties.map((difficulty) => <option key={difficulty} value={difficulty}>{difficulty}</option>)}
          </select></label>
          <label className={label}>Khi phát hiện prompt injection<select className={input} name="injection_action" defaultValue={existing?.injection_action ?? "flag"}>
            <option value="flag">Gắn cờ quan sát (flag)</option>
            <option value="block">Chặn yêu cầu (block)</option>
          </select>
            <span className="text-xs font-normal text-[var(--muted)]">Chọn <code>block</code> sẽ từ chối request nghi chèn lệnh với mã <code>SAFETY_BLOCKED</code>. Đổi lựa chọn này sẽ tạo phiên bản mới và phải chạy lại hồi quy F05.</span>
          </label>
          <label className={label}>Khi hết ứng viên<select className={input} value={exhausted}
            onChange={(event) => setExhausted(event.target.value as PolicyInput["on_exhausted"])}>
            <option value="error">Trả lỗi</option><option value="global_fallback">Thử dự phòng chung</option>
          </select></label>
          {exhausted === "global_fallback" &&
            <Fallbacks items={globalFallback} options={options} onChange={setGlobalFallback} />}
        </div>
      </fieldset>
      <ErrorNote message={error} />
      <div className="flex justify-end gap-2">
        <button className={btnGhost} type="button" disabled={busy} onClick={onCancel}>Hủy</button>
        <button className={btnPrimary} type="submit" disabled={busy || !options.length}>Lưu bản nháp</button>
      </div>
    </form>
  </Card>;
}
