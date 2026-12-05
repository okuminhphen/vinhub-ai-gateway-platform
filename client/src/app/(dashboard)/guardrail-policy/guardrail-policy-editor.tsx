"use client";

import { useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import { messageOf, type CatalogModel } from "@/lib/f03Api";
import {
  guardrailApi,
  piiEntities,
  type GuardrailAction,
  type GuardrailPolicyInput,
  type GuardrailPolicyVersion,
  type GuardrailPreset,
  type PiiAction,
  type PiiEntityType,
  type Sensitivity,
} from "@/lib/guardrailApi";
import { tr } from "@/lib/i18n";

const labelCls = "grid gap-1 text-sm font-medium";
const grid2 = "grid gap-3 sm:grid-cols-2";

function splitLines(text: string): string[] {
  return text
    .split(/\r?\n|,/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function splitRegexLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
}

export function GuardrailPolicyEditor({
  existing,
  existingPolicies,
  presets,
  models,
  apps,
  onSaved,
  onCancel,
}: {
  existing: GuardrailPolicyVersion | null;
  existingPolicies: GuardrailPolicyVersion[];
  presets: GuardrailPreset[];
  models: CatalogModel[];
  apps: Application[];
  onSaved: (policy: GuardrailPolicyVersion) => Promise<void>;
  onCancel: () => void;
}) {
  const usedAppIds = new Set(existingPolicies.map((p) => p.application_id));
  const selectableApps = existing ? apps : apps.filter((app) => !usedAppIds.has(app.id));

  const [name, setName] = useState(existing?.name ?? "");
  const [appId, setAppId] = useState(existing?.application_id ?? selectableApps[0]?.id ?? "");
  const [description, setDescription] = useState(existing?.description ?? "");

  // 1. PII
  const [piiEnabled, setPiiEnabled] = useState(existing?.pii.enabled ?? true);
  const [piiInputAction, setPiiInputAction] = useState<PiiAction>(existing?.pii.input_action ?? "mask");
  const [piiOutputAction, setPiiOutputAction] = useState<PiiAction>(existing?.pii.output_action ?? "mask");
  const [selectedEntities, setSelectedEntities] = useState<PiiEntityType[]>(
    () => existing?.pii.entities ?? piiEntities.map((e) => e.id),
  );

  // 2. Prompt Injection
  const [injEnabled, setInjEnabled] = useState(existing?.prompt_injection.enabled ?? true);
  const [injAction, setInjAction] = useState<GuardrailAction>(existing?.prompt_injection.action ?? "flag");
  const [injSensitivity, setInjSensitivity] = useState<Sensitivity>(existing?.prompt_injection.sensitivity ?? "medium");
  const [injBlockMsg, setInjBlockMsg] = useState(
    existing?.prompt_injection.block_message ?? "Request blocked by enterprise prompt-injection guardrail.",
  );

  // 3. Egress & Model Boundary
  const [allowExternal, setAllowExternal] = useState(existing?.egress.allow_external_providers ?? true);
  const [blockedModels, setBlockedModels] = useState<string[]>(existing?.egress.blocked_model_ids ?? []);
  const [maxInputChars, setMaxInputChars] = useState(
    existing?.egress.max_input_chars != null ? String(existing.egress.max_input_chars) : "",
  );

  // 4. Content / Topic / Keyword DLP
  const [cfEnabled, setCfEnabled] = useState(existing?.content_filter.enabled ?? false);
  const [cfAction, setCfAction] = useState<GuardrailAction>(existing?.content_filter.action ?? "block");
  const [deniedTopics, setDeniedTopics] = useState((existing?.content_filter.denied_topics ?? []).join(", "));
  const [blockedKeywords, setBlockedKeywords] = useState((existing?.content_filter.blocked_keywords ?? []).join(", "));
  const [blockedRegexes, setBlockedRegexes] = useState((existing?.content_filter.blocked_regexes ?? []).join("\n"));

  // 5. Output Safety
  const [outEnabled, setOutEnabled] = useState(existing?.output_guard.enabled ?? false);
  const [blockLeakage, setBlockLeakage] = useState(existing?.output_guard.block_prompt_leakage ?? true);
  const [outBlockedKeywords, setOutBlockedKeywords] = useState((existing?.output_guard.blocked_keywords ?? []).join(", "));
  const [fallbackResponse, setFallbackResponse] = useState(
    existing?.output_guard.fallback_response ??
      "The generated response was filtered by enterprise safety guardrails.",
  );

  const [cloneSourceId, setCloneSourceId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  function applyConfig(cfg: Pick<GuardrailPolicyInput, "pii" | "prompt_injection" | "egress" | "content_filter" | "output_guard">) {
    setPiiEnabled(cfg.pii.enabled);
    setPiiInputAction(cfg.pii.input_action);
    setPiiOutputAction(cfg.pii.output_action);
    setSelectedEntities([...cfg.pii.entities]);

    setInjEnabled(cfg.prompt_injection.enabled);
    setInjAction(cfg.prompt_injection.action);
    setInjSensitivity(cfg.prompt_injection.sensitivity);
    setInjBlockMsg(cfg.prompt_injection.block_message);

    setAllowExternal(cfg.egress.allow_external_providers);
    setBlockedModels([...cfg.egress.blocked_model_ids]);
    setMaxInputChars(cfg.egress.max_input_chars != null ? String(cfg.egress.max_input_chars) : "");

    setCfEnabled(cfg.content_filter.enabled);
    setCfAction(cfg.content_filter.action);
    setDeniedTopics(cfg.content_filter.denied_topics.join(", "));
    setBlockedKeywords(cfg.content_filter.blocked_keywords.join(", "));
    setBlockedRegexes(cfg.content_filter.blocked_regexes.join("\n"));

    setOutEnabled(cfg.output_guard.enabled);
    setBlockLeakage(cfg.output_guard.block_prompt_leakage);
    setOutBlockedKeywords(cfg.output_guard.blocked_keywords.join(", "));
    setFallbackResponse(cfg.output_guard.fallback_response);
  }

  function applyClone(policyId: string) {
    setCloneSourceId(policyId);
    const source = existingPolicies.find((p) => p.id === policyId);
    if (!source) return;
    applyConfig(source);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!appId) {
      setError(tr("Chọn một ứng dụng cho guardrail policy.", "Select an application for this guardrail policy."));
      return;
    }

    const parsedMaxChars = maxInputChars.trim() ? Number(maxInputChars.trim()) : null;
    if (parsedMaxChars !== null && (!Number.isInteger(parsedMaxChars) || parsedMaxChars < 100)) {
      setError(tr("Giới hạn ký tự đầu vào phải là số nguyên >= 100.", "Max input characters must be an integer >= 100."));
      return;
    }

    const payload: Omit<GuardrailPolicyInput, "application_id"> = {
      name: name.trim(),
      description: description.trim(),
      pii: {
        enabled: piiEnabled,
        input_action: piiInputAction,
        output_action: piiOutputAction,
        entities: selectedEntities,
      },
      prompt_injection: {
        enabled: injEnabled,
        action: injAction,
        sensitivity: injSensitivity,
        block_message: injBlockMsg.trim() || "Request blocked by enterprise prompt-injection guardrail.",
      },
      egress: {
        allow_external_providers: allowExternal,
        blocked_model_ids: blockedModels,
        max_input_chars: parsedMaxChars,
      },
      content_filter: {
        enabled: cfEnabled,
        action: cfAction,
        denied_topics: splitLines(deniedTopics),
        blocked_keywords: splitLines(blockedKeywords),
        blocked_regexes: splitRegexLines(blockedRegexes),
      },
      output_guard: {
        enabled: outEnabled,
        block_prompt_leakage: blockLeakage,
        blocked_keywords: splitLines(outBlockedKeywords),
        fallback_response:
          fallbackResponse.trim() || "The generated response was filtered by enterprise safety guardrails.",
      },
    };

    setBusy(true);
    setError("");
    try {
      const saved = existing
        ? await guardrailApi.update(existing.id, payload)
        : await guardrailApi.create({ ...payload, application_id: appId });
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
            ? tr("Tạo phiên bản Guardrail Policy mới", "Create new Guardrail Policy version")
            : tr("Tạo Guardrail Policy chuẩn doanh nghiệp (1 App = 1 Policy)", "Create Enterprise Guardrail Policy (1 App = 1 Policy)")}
        </h2>
        <p className="text-xs text-[var(--muted)]">
          {tr(
            "Áp dụng độc lập cho 1 ứng dụng với quản lý phiên bản và rollback tức thì.",
            "Scoped to a single application with immutable versioning and instant rollback.",
          )}
        </p>
      </div>

      {!existing && selectableApps.length === 0 ? (
        <div className="space-y-3">
          <p className="text-sm text-[var(--muted)]">
            {tr(
              "Tất cả ứng dụng hiện có đều đã có Guardrail Policy. Hãy chọn “Phiên bản mới” trên policy của ứng dụng cần chỉnh sửa.",
              "All applications already have a Guardrail Policy. Choose “New version” on an existing policy to update it.",
            )}
          </p>
          <button className={btnGhost} type="button" onClick={onCancel}>
            {tr("Quay lại", "Back")}
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-5">
          {!existing && (presets.length > 0 || existingPolicies.length > 0) && (
            <div className="space-y-3 rounded-lg border border-[var(--line)] bg-[var(--soft)] p-3">
              {presets.length > 0 && (
                <div className="space-y-2">
                  <p className="text-xs font-semibold uppercase text-[var(--muted)]">
                    {tr("Mẫu chuẩn doanh nghiệp (Preset)", "Enterprise Presets")}
                  </p>
                  <div className="grid gap-2 sm:grid-cols-3">
                    {presets.map((preset) => (
                      <button
                        key={preset.id}
                        type="button"
                        onClick={() => {
                          applyConfig(preset);
                          if (!name.trim()) setName(preset.name);
                        }}
                        className="rounded-md border border-[var(--line)] bg-[var(--surface)] p-2.5 text-left transition hover:border-[var(--brand)]"
                      >
                        <p className="text-sm font-semibold">{preset.name}</p>
                        <p className="mt-0.5 text-xs text-[var(--muted)]">{preset.summary}</p>
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {existingPolicies.length > 0 && (
                <label className={labelCls}>
                  {tr("Hoặc sao chép từ Guardrail Policy của app khác", "Or clone from another application's Guardrail Policy")}
                  <select
                    className={input}
                    value={cloneSourceId}
                    onChange={(event) => applyClone(event.target.value)}
                  >
                    <option value="">{tr("— Không sao chép —", "— Do not clone —")}</option>
                    {existingPolicies.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.version})
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          )}

          <fieldset disabled={busy} className="space-y-5">
            {/* Basic Info */}
            <div className={grid2}>
              <label className={labelCls}>
                {tr("Tên Guardrail Policy", "Guardrail policy name")}
                <input
                  className={input}
                  required
                  maxLength={200}
                  value={name}
                  placeholder={tr("VD: Customer Support Guardrail", "e.g. Customer Support Guardrail")}
                  onChange={(event) => setName(event.target.value)}
                />
              </label>
              <label className={labelCls}>
                {tr("Ứng dụng áp dụng", "Target application")}
                <select
                  className={input}
                  required
                  value={appId}
                  disabled={Boolean(existing)}
                  onChange={(event) => setAppId(event.target.value)}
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
            <label className={labelCls}>
              {tr("Mô tả tuân thủ / phạm vi áp dụng", "Compliance notes / description")}
              <input
                className={input}
                maxLength={500}
                value={description}
                placeholder={tr("VD: Áp dụng chuẩn bảo vệ PII nội bộ & chặn prompt injection", "e.g. Enforces enterprise PII redaction and injection blocking")}
                onChange={(event) => setDescription(event.target.value)}
              />
            </label>

            {/* 1. PII */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("1. Bảo vệ dữ liệu nhạy cảm & PII", "1. PII & Sensitive Data Protection")}
              </legend>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={piiEnabled} onChange={(e) => setPiiEnabled(e.target.checked)} />
                {tr("Bật bộ lọc PII", "Enable PII protection")}
              </label>
              {piiEnabled && (
                <>
                  <div className={grid2}>
                    <label className={labelCls}>
                      {tr("Xử lý PII đầu vào (Prompt)", "Input PII action")}
                      <select
                        className={input}
                        value={piiInputAction}
                        onChange={(e) => setPiiInputAction(e.target.value as PiiAction)}
                      >
                        <option value="mask">{tr("Che dữ liệu (Mask)", "Mask / Redact")}</option>
                        <option value="block">{tr("Chặn request (Block)", "Block request")}</option>
                        <option value="off">{tr("Tắt", "Off")}</option>
                      </select>
                    </label>
                    <label className={labelCls}>
                      {tr("Xử lý PII đầu ra (Response)", "Output PII action")}
                      <select
                        className={input}
                        value={piiOutputAction}
                        onChange={(e) => setPiiOutputAction(e.target.value as PiiAction)}
                      >
                        <option value="mask">{tr("Che dữ liệu (Mask)", "Mask / Redact")}</option>
                        <option value="block">{tr("Chặn & thay bằng fallback (Block)", "Block & replace with fallback")}</option>
                        <option value="off">{tr("Tắt", "Off")}</option>
                      </select>
                    </label>
                  </div>
                  <div className="space-y-1">
                    <p className="text-xs font-medium text-[var(--muted)]">
                      {tr("Loại thực thể PII cần kiểm soát", "Protected PII entities")}
                    </p>
                    <div className="flex flex-wrap gap-x-5 gap-y-2">
                      {piiEntities.map((entity) => (
                        <label key={entity.id} className="flex items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            checked={selectedEntities.includes(entity.id)}
                            onChange={(e) =>
                              setSelectedEntities((curr) =>
                                e.target.checked ? [...curr, entity.id] : curr.filter((x) => x !== entity.id),
                              )
                            }
                          />
                          {entity.label}
                        </label>
                      ))}
                    </div>
                  </div>
                </>
              )}
            </fieldset>

            {/* 2. Prompt Injection */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("2. Phòng chống Prompt Injection & Jailbreak", "2. Prompt Injection & Jailbreak Defense")}
              </legend>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={injEnabled} onChange={(e) => setInjEnabled(e.target.checked)} />
                {tr("Bật phát hiện Prompt Injection", "Enable prompt injection detection")}
              </label>
              {injEnabled && (
                <>
                  <div className={grid2}>
                    <label className={labelCls}>
                      {tr("Hành động khi phát hiện", "Action on detection")}
                      <select
                        className={input}
                        value={injAction}
                        onChange={(e) => setInjAction(e.target.value as GuardrailAction)}
                      >
                        <option value="flag">{tr("Gắn cờ quan sát (Flag)", "Flag for observability")}</option>
                        <option value="block">{tr("Chặn yêu cầu (Block · SAFETY_BLOCKED)", "Block request (SAFETY_BLOCKED)")}</option>
                      </select>
                    </label>
                    <label className={labelCls}>
                      {tr("Độ nhạy phát hiện", "Detection sensitivity")}
                      <select
                        className={input}
                        value={injSensitivity}
                        onChange={(e) => setInjSensitivity(e.target.value as Sensitivity)}
                      >
                        <option value="low">{tr("Thấp (Ít cảnh báo giả)", "Low (Fewer false positives)")}</option>
                        <option value="medium">{tr("Trung bình (Khuyên dùng)", "Medium (Recommended)")}</option>
                        <option value="high">{tr("Cao (Kiểm soát nghiêm ngặt)", "High (Strict defense)")}</option>
                      </select>
                    </label>
                  </div>
                  <label className={labelCls}>
                    {tr("Thông báo từ chối khi chặn", "Custom block message")}
                    <input
                      className={input}
                      maxLength={400}
                      value={injBlockMsg}
                      onChange={(e) => setInjBlockMsg(e.target.value)}
                    />
                  </label>
                </>
              )}
            </fieldset>

            {/* 3. Data Egress & Model Boundary */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("3. Ranh giới dữ liệu ra ngoài (Data Egress) & Model", "3. Data Egress & Model Boundary")}
              </legend>
              <div className={grid2}>
                <label className="flex items-center gap-2 text-sm font-medium">
                  <input
                    type="checkbox"
                    checked={allowExternal}
                    onChange={(e) => setAllowExternal(e.target.checked)}
                  />
                  {tr("Cho phép gửi dữ liệu ra provider bên ngoài", "Allow external cloud providers")}
                </label>
                <label className={labelCls}>
                  {tr("Giới hạn độ dài prompt (ký tự, để trống = không giới hạn)", "Max input length (chars, blank = unlimited)")}
                  <input
                    className={input}
                    type="number"
                    min="100"
                    max="500000"
                    step="1"
                    value={maxInputChars}
                    placeholder="32000"
                    onChange={(e) => setMaxInputChars(e.target.value)}
                  />
                </label>
              </div>
              {models.length > 0 && (
                <div className="space-y-1">
                  <p className="text-xs font-medium text-[var(--muted)]">
                    {tr("Chặn các model cụ thể đối với ứng dụng này", "Explicitly deny specific models for this app")}
                  </p>
                  <div className="flex flex-wrap gap-x-5 gap-y-2">
                    {models.map((m) => (
                      <label key={m.id} className="flex items-center gap-2 text-sm">
                        <input
                          type="checkbox"
                          checked={blockedModels.includes(m.id)}
                          onChange={(e) =>
                            setBlockedModels((curr) =>
                              e.target.checked ? [...curr, m.id] : curr.filter((x) => x !== m.id),
                            )
                          }
                        />
                        {m.model_name}
                      </label>
                    ))}
                  </div>
                </div>
              )}
            </fieldset>

            {/* 4. Content, Topic & Keyword DLP */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("4. Bộ lọc chủ đề, từ khóa & DLP Regex", "4. Content, Topic & Keyword DLP Filter")}
              </legend>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={cfEnabled} onChange={(e) => setCfEnabled(e.target.checked)} />
                {tr("Bật bộ lọc nội dung & DLP", "Enable content & DLP filtering")}
              </label>
              {cfEnabled && (
                <>
                  <label className={labelCls}>
                    {tr("Hành động khi khớp quy tắc", "Action on match")}
                    <select
                      className={input}
                      value={cfAction}
                      onChange={(e) => setCfAction(e.target.value as GuardrailAction)}
                    >
                      <option value="block">{tr("Chặn request (Block)", "Block request")}</option>
                      <option value="flag">{tr("Gắn cờ quan sát (Flag)", "Flag only")}</option>
                    </select>
                  </label>
                  <div className={grid2}>
                    <label className={labelCls}>
                      {tr("Chủ đề bị cấm (phân tách bằng dấu phẩy)", "Denied topics (comma-separated)")}
                      <input
                        className={input}
                        value={deniedTopics}
                        placeholder="credentials_leak, internal_pricing, legal_advice"
                        onChange={(e) => setDeniedTopics(e.target.value)}
                      />
                    </label>
                    <label className={labelCls}>
                      {tr("Từ khóa bị cấm (phân tách bằng dấu phẩy)", "Blocked keywords (comma-separated)")}
                      <input
                        className={input}
                        value={blockedKeywords}
                        placeholder="confidential, project-omega, secret key"
                        onChange={(e) => setBlockedKeywords(e.target.value)}
                      />
                    </label>
                  </div>
                  <label className={labelCls}>
                    {tr("Biểu thức Regex DLP (mỗi dòng một mẫu)", "Custom DLP Regex patterns (one per line)")}
                    <textarea
                      className={`${input} font-mono text-xs`}
                      rows={2}
                      value={blockedRegexes}
                      placeholder={String.raw`\bACC-\d{8}\b`}
                      onChange={(e) => setBlockedRegexes(e.target.value)}
                    />
                  </label>
                </>
              )}
            </fieldset>

            {/* 5. Output Safety */}
            <fieldset className="space-y-3 rounded-md border border-[var(--line)] p-3">
              <legend className="px-1 text-sm font-semibold">
                {tr("5. Kiểm soát an toàn đầu ra (Output Guardrail)", "5. Output Safety & Leakage Guardrail")}
              </legend>
              <label className="flex items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={outEnabled} onChange={(e) => setOutEnabled(e.target.checked)} />
                {tr("Bật kiểm soát đầu ra của model", "Enable output guardrail")}
              </label>
              {outEnabled && (
                <>
                  <label className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={blockLeakage}
                      onChange={(e) => setBlockLeakage(e.target.checked)}
                    />
                    {tr("Chặn rò rỉ system prompt / private key trong câu trả lời", "Block system prompt & private key leakage in output")}
                  </label>
                  <div className={grid2}>
                    <label className={labelCls}>
                      {tr("Từ khóa cấm ở đầu ra (phân tách dấu phẩy)", "Blocked output keywords (comma-separated)")}
                      <input
                        className={input}
                        value={outBlockedKeywords}
                        placeholder="BEGIN PRIVATE KEY, sk-proj-"
                        onChange={(e) => setOutBlockedKeywords(e.target.value)}
                      />
                    </label>
                    <label className={labelCls}>
                      {tr("Câu trả lời thay thế an toàn", "Safe fallback response")}
                      <input
                        className={input}
                        maxLength={500}
                        value={fallbackResponse}
                        onChange={(e) => setFallbackResponse(e.target.value)}
                      />
                    </label>
                  </div>
                </>
              )}
            </fieldset>
          </fieldset>

          <ErrorNote message={error} />
          <div className="flex justify-end gap-2">
            <button className={btnGhost} type="button" onClick={onCancel} disabled={busy}>
              {tr("Hủy", "Cancel")}
            </button>
            <button className={btnPrimary} type="submit" disabled={busy}>
              {busy ? tr("Đang lưu…", "Saving…") : tr("Lưu phiên bản Guardrail", "Save Guardrail version")}
            </button>
          </div>
        </form>
      )}
    </Card>
  );
}
