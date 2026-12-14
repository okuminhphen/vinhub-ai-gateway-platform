"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, FilterToolbar, SlideOverDrawer, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SettingSwitch } from "@/components/SettingSwitch";
import { ApiClientError } from "@/lib/f02Api";
import { f03Api, messageOf, type CatalogModel, type PriceInput, type Provider } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { PROVIDER_VENDORS, vendorOfEndpoint, type ProviderVendor } from "@/lib/providerVendors";
import { routerModelLabel, routerModelStatus, sortCatalogModels, type RouterCatalog } from "@/lib/routingReason";
import { CatalogStatusField } from "./catalog-controls";

const fields = "grid gap-4 sm:grid-cols-2";
const label = "grid min-w-0 content-start gap-1 text-sm font-medium";
const ctrlCls = "h-[34px] rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)]";
const fieldGroup = "min-w-0 border-0 p-0";
const legend = "mb-2 text-xs font-semibold uppercase tracking-wider text-[var(--muted)]";
const dateFormat = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short", timeZone: "UTC" });
const vendors = PROVIDER_VENDORS;
type Vendor = ProviderVendor;
type FormProps = { cancel: () => void; refresh: () => Promise<void>; onSuccess: (message: string) => void };
type Verification = {
  title: string;
  summary: [string, string][];
  submitLabel: string;
  pendingLabel: string;
  successMessage: string;
  submit: () => Promise<unknown>;
};
type FormError = { message: string; retryable: boolean };

const fieldNames: Record<string, string> = {
  get base_url() { return tr("Nhà cung cấp", "Provider"); },
  get secret_ref() { return tr("Kết nối provider", "Provider connection"); },
  api_key: "API key",
  provider_id: "Provider",
  model_name: "Model ID",
  get context_limit() { return tr("Giới hạn context", "Context limit"); },
  get "capabilities.max_output_tokens"() { return tr("Giới hạn token đầu ra", "Output token limit"); },
  get price() { return tr("Giá", "Price"); },
};

function describeError(reason: unknown): FormError {
  const details = reason instanceof ApiClientError ? reason.details : undefined;
  const message = messageOf(reason);
  if (typeof details !== "object" || details === null) {
    return { message, retryable: false };
  }
  const field = "field" in details && typeof details.field === "string" ? fieldNames[details.field] : undefined;
  return {
    message: field ? field + " · " + message : message,
    retryable: "retryable" in details && details.retryable === true,
  };
}

function useCatalogSave({ refresh, cancel, onSuccess }: FormProps) {
  const [review, setReview] = useState<Verification>();
  const [error, setError] = useState<FormError>();
  const [busy, setBusy] = useState(false);

  async function save(submit: () => Promise<unknown>, successMessage: string) {
    setError(undefined);
    setBusy(true);
    try {
      await submit();
      await refresh();
      cancel();
      onSuccess(successMessage);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setBusy(false);
    }
  }

  return { review, setReview, error, setError, busy, save };
}

function VerificationDialog({ review, error, busy, onBack, onConfirm }: {
  review: Verification;
  error?: FormError;
  busy: boolean;
  onBack: () => void;
  onConfirm: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  return <dialog ref={ref} aria-labelledby="catalog-review-title"
    className="m-auto max-h-[90vh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 text-[var(--ink)] shadow-xl backdrop:bg-black/45"
    onCancel={(event) => { event.preventDefault(); if (!busy) onBack(); }}>
    <h2 id="catalog-review-title" className="mb-4 text-lg font-semibold">{review.title}</h2>
    <dl className="mb-4 grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] gap-2 text-sm">
      {review.summary.map(([name, value]) => <div key={name} className="contents">
        <dt className="text-[var(--muted)]">{name}</dt><dd className="break-words font-medium">{value}</dd>
      </div>)}
    </dl>
    {busy && <p role="status" className="text-sm">{review.pendingLabel}</p>}
    <ErrorNote message={error?.message ? tr(`${review.title} thất bại. ${error.message}`, `${review.title} failed. ${error.message}`) : ""} />
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <button className={btnGhost} disabled={busy} type="button" onClick={onBack}>{tr("Quay lại chỉnh sửa", "Back to editing")}</button>
      <button className={btnPrimary} disabled={busy || !!(error && !error.retryable)} type="button" onClick={onConfirm}>
        {busy ? review.pendingLabel : error ? tr("Thử lại và lưu", "Retry and save") : review.submitLabel}
      </button>
    </div>
  </dialog>;
}

function Review({ state }: { state: ReturnType<typeof useCatalogSave> }) {
  const { review, error, busy, setReview, setError, save } = state;
  if (!review) return <ErrorNote message={error?.message ?? ""} />;
  return <VerificationDialog review={review} error={error} busy={busy}
    onBack={() => { setReview(undefined); setError(undefined); }}
    onConfirm={() => { void save(review.submit, review.successMessage); }} />;
}

function EditActions({ cancel, busy, isNew, verifyLabel, canVerify }: {
  cancel: () => void;
  busy: boolean;
  isNew: boolean;
  verifyLabel: string;
  canVerify: boolean;
}) {
  return <div className="flex flex-wrap justify-end gap-2 border-t border-[var(--line)] pt-4">
    <button className={btnGhost} disabled={busy} type="button" onClick={cancel}>{tr("Hủy", "Cancel")}</button>
    {!isNew && <button className={btnGhost} disabled={busy} type="submit">{busy ? tr("Đang lưu…", "Saving…") : tr("Lưu chỉnh sửa", "Save changes")}</button>}
    <button className={btnPrimary} disabled={busy || !canVerify} type="submit" name="intent" value="verify">
      {verifyLabel}
    </button>
  </div>;
}

function ProviderForm({ provider, ...formProps }: FormProps & { provider: Provider | null }) {
  const state = useCatalogSave(formProps);
  const existingVendor = vendorOfEndpoint(provider?.base_url);
  const [vendor, setVendor] = useState<Vendor | "">(existingVendor ?? "");
  const connection = vendor ? vendors[vendor] : undefined;
  const canVerify = !!connection && provider?.kind !== "internal";
  const keyRequired = !provider || vendor !== (existingVendor ?? "");

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    state.setError(undefined);
    const form = new FormData(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    const name = String(form.get("name")).trim();
    const status = form.get("status") as Provider["status"];
    const apiKey = String(form.get("api_key") ?? "").trim();
    const values = { name, status };
    const verify = keyRequired || !!apiKey || form.get("intent") === "verify";
    if (provider && !verify) {
      void state.save(() => f03Api.editProvider(provider.id, values),
        tr(`Đã lưu provider ${name}.`, `Provider saved: ${name}.`));
      return;
    }
    if (!connection || !canVerify) return;
    const binding = { ...values, base_url: connection.base_url, api_key: apiKey || undefined };
    state.setReview({
      title: tr("Xác minh kết nối provider", "Verify provider connection"),
      summary: [
        [tr("Nhà cung cấp", "Provider"), connection.label], [tr("Tên hiển thị", "Display name"), name],
        [tr("Endpoint chính thức", "Official endpoint"), connection.base_url],
        ["API key", apiKey ? `•••• ${apiKey.slice(-4)}`
          : provider?.credential_last4 ? `•••• ${provider.credential_last4}` : tr("Dùng cấu hình server", "Use server configuration")],
        ...(provider ? [[tr("Các model liên quan", "Related models"), tr("Cần gọi thử lại để dùng trong policy mới.", "Run a test call again before using them in a new policy.")] as [string, string]] : []),
      ],
      submitLabel: tr("Xác minh và lưu", "Verify and save"),
      pendingLabel: tr("Đang xác minh kết nối…", "Verifying connection…"),
      successMessage: provider
        ? tr(`Đã xác minh và lưu provider ${name}.`, `Provider verified and saved: ${name}.`)
        : tr(`Đã thêm provider ${name}.`, `Provider added: ${name}.`),
      submit: () => provider
        ? f03Api.editProvider(provider.id, { ...binding, verify: true })
        : f03Api.addProvider({ ...binding, secret_ref: connection.secret_ref, kind: "external" }),
    });
  }

  return (
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={state.busy} className={fields}>
        <label className={label}>{tr("Nhà cung cấp", "Provider")}{" "}
          <select className={input} value={vendor} disabled={provider?.kind === "internal"} required={!provider}
            onChange={(event) => setVendor(event.target.value as Vendor | "")}>
            <option value="" disabled>{provider ? tr("Cấu hình hiện có", "Existing configuration") : tr("Chọn nhà cung cấp", "Choose a provider")}</option>
            {Object.entries(vendors).map(([id, option]) => <option key={id} value={id}>{option.label}</option>)}
          </select>
        </label>
        <label className={label}>{tr("Tên hiển thị", "Display name")}<input className={input} name="name" defaultValue={provider?.name} maxLength={100} required /></label>
        {(connection || !provider) && (
          <label className={`${label} sm:col-span-2`}>
            {provider ? tr("Thay API key", "Replace API key") : "API key"}
            <input className={input} type="password" name="api_key" autoComplete="new-password"
              minLength={12} maxLength={512} required={keyRequired}
              placeholder={provider?.credential_last4 ? `•••• ${provider.credential_last4}` : undefined} />
            {provider && <span className="text-xs font-normal text-[var(--muted)]">{tr("Để trống để dùng key hiện tại.", "Leave blank to keep the current key.")}</span>}
          </label>
        )}
        {connection && (
          <p className="sm:col-span-2 min-w-0 break-all text-xs text-[var(--muted)]">
            {tr("Endpoint chính thức", "Official endpoint")}{" "}<code className="font-mono text-[var(--ink)]">{connection.base_url}</code>
          </p>
        )}
        <div className="sm:col-span-2 border-t border-[var(--line)] pt-3">
          <CatalogStatusField name="status" label={tr("Bật provider", "Enable provider")} initialValue={provider?.status !== "disabled"} />
        </div>
      </fieldset>
      <EditActions busy={state.busy} cancel={formProps.cancel} isNew={!provider} canVerify={canVerify} verifyLabel={tr("Xác minh kết nối", "Verify connection")} />
      <Review state={state} />
    </form>
  );
}

function VerificationBadge({ verifiedAt }: { verifiedAt: string | null }) {
  return <span className="whitespace-nowrap" title={verifiedAt ? dateFormat.format(new Date(verifiedAt)) + " UTC" : undefined}>
    <StatusBadge tone={verifiedAt ? "green" : "amber"}>{verifiedAt ? tr("Đã xác minh", "Verified") : tr("Chưa xác minh", "Not verified")}</StatusBadge>
  </span>;
}

type PanelFeedback = Pick<FormProps, "refresh" | "onSuccess">;

export function ProvidersPanel({ providers, refresh, onSuccess }: PanelFeedback & { providers: Provider[] }) {
  const [selected, select] = useState<Provider | null | undefined>();
  return (
    <div id="catalog-providers" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-[var(--muted)]">
          {tr("Kết nối nhà cung cấp LLM và xác minh API key phía server.", "Connect LLM providers and verify server-side credentials.")}
        </p>
        <button className={btnPrimary} type="button" onClick={() => select(null)}>
          + {tr("Thêm provider", "Add provider")}
        </button>
      </div>
      <Card className="overflow-hidden p-0">
        <DataTable rows={providers} rowKey={(row) => row.id} pageSize={8} empty={tr("Chưa có provider.", "No providers yet.")} columns={[
          { header: tr("Nhà cung cấp", "Provider"), cell: (row) => <><strong>{row.name}</strong><div className="break-all font-mono text-[11px] text-[var(--muted)]">{row.base_url}</div></> },
          { header: "API key", className: "whitespace-nowrap", cell: (row) =>
            row.credential_last4 ? <code className="font-mono text-xs">•••• {row.credential_last4}</code> : <span className="text-xs text-[var(--muted)]">{tr("Cấu hình server", "Server configuration")}</span> },
          { header: tr("Trạng thái", "Status"), cell: (row) => <StatusBadge tone={row.status === "active" ? "green" : "gray"}>{row.status === "active" ? tr("Đang bật", "Enabled") : tr("Đã tắt", "Disabled")}</StatusBadge> },
          { header: tr("Xác minh", "Verification"), cell: (row) => <VerificationBadge verifiedAt={row.verified_at} /> },
          { header: tr("Thao tác", "Actions"), className: "text-right", cell: (row) => <button className={`${btnGhost} h-7 px-2.5 text-xs`} type="button" aria-label={tr("Sửa provider ", "Edit provider ") + row.name} onClick={() => select(row)}>{tr("Sửa", "Edit")}</button> },
        ]} />
      </Card>
      {selected !== undefined && (
        <SlideOverDrawer
          title={selected ? tr("Sửa provider", "Edit provider") : tr("Thêm provider", "Add provider")}
          subtitle={selected ? selected.name : tr("Cấu hình kết nối và xác minh key với endpoint chính thức", "Configure connection and verify credentials")}
          onClose={() => select(undefined)}
        >
          <ProviderForm key={selected?.id ?? "new"} provider={selected} refresh={refresh} cancel={() => select(undefined)} onSuccess={onSuccess} />
        </SlideOverDrawer>
      )}
    </div>
  );
}

function priceFrom(form: FormData): PriceInput | undefined {
  const price_in = String(form.get("price_in") ?? "");
  const price_out = String(form.get("price_out") ?? "");
  const effective = String(form.get("effective_from") ?? "");
  if (!price_in && !price_out && !effective) return undefined;
  if (!price_in || !price_out) throw new Error(tr("Nhập cả giá input và giá output.", "Enter both input and output prices."));
  return { price_in, price_out, ...(effective ? { effective_from: new Date(effective + "Z").toISOString() } : {}) };
}

function parseCapabilities(value: string): CatalogModel["capabilities"] {
  const parsed: unknown = JSON.parse(value || "{}");
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error(tr("Capabilities phải là một đối tượng JSON.", "Capabilities must be a JSON object."));
  }
  return parsed as CatalogModel["capabilities"];
}

function capabilitiesFrom(form: FormData): CatalogModel["capabilities"] {
  const capabilities = parseCapabilities(String(form.get("capabilities") ?? ""));
  delete capabilities.max_output_tokens;
  const output = form.get("max_output_tokens");
  if (output) capabilities.max_output_tokens = Number(output);
  return capabilities;
}

function capabilityToggleValues(value: string) {
  try {
    return parseCapabilities(value);
  } catch {
    return null;
  }
}

const capabilityOptions = [
  { key: "function_calling", get label() { return tr("Công cụ", "Tools"); } },
  { key: "vision", get label() { return tr("Hình ảnh", "Vision"); } },
  { key: "structured_output", label: "JSON" },
] as const;

function ModelForm({ model, models, providers, ...formProps }: FormProps & {
  model: CatalogModel | null;
  models: CatalogModel[];
  providers: Provider[];
}) {
  const state = useCatalogSave(formProps);
  const provider = providers.find((p) => p.id === model?.provider_id);
  const eligible = providers.filter((p) => p.verified_at && p.status === "active");
  const [providerId, setProviderId] = useState(provider?.id ?? "");
  const [manualId, setManualId] = useState(false);
  const [reload, setReload] = useState(0);
  const [discovery, setDiscovery] = useState<{
    key: string;
    result: { items: { id: string }[] } | { error: string };
  }>();
  const discoveryKey = !model && providerId ? JSON.stringify([providerId, reload]) : "";
  useEffect(() => {
    if (!discoveryKey) return;
    let current = true;
    f03Api.availableModels(providerId).then((result) => {
      if (current) setDiscovery({ key: discoveryKey, result });
    }).catch((error: unknown) => {
      if (current) setDiscovery({ key: discoveryKey, result: { error: messageOf(error) } });
    });
    return () => { current = false; };
  }, [providerId, discoveryKey]);
  const result = discovery?.key === discoveryKey ? discovery.result : undefined;
  const existingIds = new Set(models.filter((row) => row.provider_id === providerId).map((row) => row.model_name));
  const options = result && "items" in result ? result.items.filter(({ id }) => !existingIds.has(id)) : [];
  const canChooseModel = !!model || !!providerId && (manualId || options.length > 0);
  const defaultOutput = model?.capabilities.max_output_tokens;
  const [capabilitiesJson, setCapabilitiesJson] = useState(() => {
    const capabilities = { ...(model?.capabilities ?? { chat: true }) };
    delete capabilities.max_output_tokens;
    return JSON.stringify(capabilities, null, 2);
  });
  const switchValues = capabilityToggleValues(capabilitiesJson);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    state.setError(undefined);
    const form = new FormData(event.currentTarget, (event.nativeEvent as SubmitEvent).submitter);
    const context = String(form.get("context_limit") ?? "");
    try {
      const data = {
        enabled: form.get("enabled") === "active",
        context_limit: context ? Number(context) : null,
        capabilities: capabilitiesFrom(form),
        price: priceFrom(form),
      };
      if (model && form.get("intent") !== "verify") {
        void state.save(() => f03Api.editModel(model.id, data),
          tr(`Đã lưu model ${model.model_name}.`, `Model saved: ${model.model_name}.`));
        return;
      }
      const selectedProvider = provider ?? eligible.find((p) => p.id === form.get("provider_id"));
      if (!selectedProvider) return;
      const name = model?.model_name ?? String(form.get("model_name")).trim();
      const price = data.price ?? model?.prices.slice().reverse().find((row) => new Date(row.effective_from) <= new Date());
      state.setReview({
        title: tr("Xác minh model", "Verify model"),
        summary: [
          ["Provider", selectedProvider.name],
          ["Model ID", name],
          [tr("Giới hạn context", "Context limit"), String(data.context_limit ?? tr("Chưa cấu hình", "Not configured"))],
          [tr("Token đầu ra", "Output tokens"), String(data.capabilities.max_output_tokens ?? tr("Chưa cấu hình", "Not configured"))],
          [tr("Giá đầu vào / đầu ra", "Input / output price"), price ? [price.price_in, price.price_out].join(" / ") + tr(" USD / 1M token", " USD / 1M tokens") : tr("Chưa cấu hình", "Not configured")],
        ],
        submitLabel: tr("Gọi thử và lưu", "Test call and save"),
        pendingLabel: tr("Đang gọi thử model…", "Running test call…"),
        successMessage: model
          ? tr(`Đã gọi thử và lưu model ${name}.`, `Model tested and saved: ${name}.`)
          : tr(`Đã thêm model ${name}.`, `Model added: ${name}.`),
        submit: () => model
          ? f03Api.editModel(model.id, { ...data, verify: true })
          : f03Api.addModel({ ...data, provider_id: selectedProvider.id, model_name: name }),
      });
    } catch (reason) {
      state.setError(describeError(reason instanceof SyntaxError ? new Error(tr("Capabilities phải là JSON hợp lệ.", "Capabilities must be valid JSON.")) : reason));
    }
  }

  return (
    <div className="space-y-4">
      {model && model.prices.length > 0 && (
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3 text-xs">
          <div className="mb-1.5 font-semibold">{tr("Lịch sử giá", "Price history")} ({model.prices.length})</div>
          <ul className="space-y-1 text-[var(--muted)]">
            {model.prices.slice().reverse().map((p) => (
              <li key={p.effective_from} className="tabular-nums">
                {tr("Đầu vào", "Input")} {p.price_in ?? "—"} / {tr("Đầu ra", "Output")} {p.price_out ?? "—"} USD / 1M token · {dateFormat.format(new Date(p.effective_from))} UTC
              </li>
            ))}
          </ul>
        </div>
      )}
      <form className="space-y-4" onSubmit={submit}>
        <fieldset disabled={state.busy} className="space-y-4">
          <fieldset className={fieldGroup}>
            <legend className={legend}>{tr("Thông tin model", "Model information")}</legend>
            <div className={fields}>
              <label className={label}>{tr("Provider đã xác minh", "Verified provider")}<select className={input} name="provider_id" value={providerId} required disabled={!!model}
                onChange={(event) => { setProviderId(event.target.value); setManualId(false); }}>
                <option value="">{tr("Chọn provider", "Choose a provider")}</option>
                {(provider ? [provider] : eligible).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select></label>
              <div className="space-y-2">
                {model || manualId ? <label className={label}>{tr("Model ID của provider", "Provider model ID")}{" "}
                  <input key={providerId} className={input} name="model_name" defaultValue={model?.model_name}
                    placeholder="gpt-5-nano" required disabled={!!model} />
                </label> : <label className={label}>{tr("Model ID của provider", "Provider model ID")}{" "}
                  <select key={providerId} className={input} name="model_name" defaultValue="" required disabled={!options.length}>
                    <option value="">{providerId ? tr("Chọn model", "Choose a model") : tr("Chọn provider trước", "Choose a provider first")}</option>
                    {options.map(({ id }) => <option key={id} value={id}>{id}</option>)}
                  </select>
                </label>}
                {!model && providerId && !manualId && <>
                  {!result && <p role="status" className="text-xs text-[var(--muted)]">{tr("Đang tải model từ provider…", "Loading models from provider…")}</p>}
                  {result && "error" in result && <>
                    <ErrorNote message={result.error} />
                    <button className={`${btnGhost} h-7 text-xs`} type="button" onClick={() => setReload((count) => count + 1)}>{tr("Tải lại danh sách", "Reload list")}</button>
                  </>}
                  {result && "items" in result && !options.length && <p className="text-xs text-[var(--muted)]">{tr("Không có model mới trong danh sách.", "No new models in the list.")}</p>}
                </>}
                {!model && providerId && <button className={`${btnGhost} h-7 text-xs`} type="button" onClick={() => setManualId((value) => !value)}>
                  {manualId ? tr("Chọn từ danh sách", "Choose from list") : tr("Nhập ID thủ công", "Enter ID manually")}
                </button>}
              </div>
            </div>
          </fieldset>
          <fieldset className={fieldGroup}>
            <legend className={legend}>{tr("Giới hạn token", "Token limits")}</legend>
            <div className={fields}>
              <label className={label}>{tr("Ngữ cảnh", "Context")}
                <input className={input} name="context_limit" type="number" min="1" step="1" defaultValue={model?.context_limit ?? ""} required={!model} />
              </label>
              <label className={label}>{tr("Đầu ra", "Output")}
                <input className={input} name="max_output_tokens" type="number" min="1" step="1" defaultValue={typeof defaultOutput === "number" ? defaultOutput : ""} required={!model} />
              </label>
            </div>
          </fieldset>
          <fieldset className={fieldGroup}>
            <legend className={legend}>{tr("Giá · USD / 1M token", "Pricing · USD / 1M tokens")}</legend>
            <div className={fields}>
              <label className={label}>{tr("Đầu vào", "Input")}<input className={input} type="number" name="price_in" min="0" step="any" required={!model} /></label>
              <label className={label}>{tr("Đầu ra", "Output")}<input className={input} type="number" name="price_out" min="0" step="any" required={!model} /></label>
              <label className={`${label} sm:col-span-2`}>{tr("Hiệu lực từ (UTC)", "Effective from (UTC)")}
                <input className={input + " min-w-0"} type="datetime-local" name="effective_from" />
              </label>
            </div>
          </fieldset>
          <fieldset className={fieldGroup + " border-t border-[var(--line)] pt-3"}>
            <legend className="sr-only">{tr("Trạng thái và tính năng", "Status and capabilities")}</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-2">
              <CatalogStatusField name="enabled" label={tr("Bật model", "Enable model")} initialValue={model?.enabled !== false} />
              {capabilityOptions.map(({ key, label }) => (
                <SettingSwitch key={key} label={label} checked={switchValues?.[key] === true} disabled={!switchValues}
                  onChange={(enabled) => setCapabilitiesJson(JSON.stringify({ ...switchValues, [key]: enabled }, null, 2))} />
              ))}
            </div>
            <details className="mt-2 text-sm">
              <summary className="w-fit cursor-pointer text-xs text-[var(--muted)]">{tr("Cấu hình JSON nâng cao", "Advanced JSON configuration")}</summary>
              <label className={label + " mt-2"}>{tr("Năng lực", "Capabilities")}
                <textarea className={input + " font-mono text-xs"} rows={4} name="capabilities" value={capabilitiesJson}
                  onChange={(event) => setCapabilitiesJson(event.target.value)} />
              </label>
            </details>
          </fieldset>
        </fieldset>
        {model && <p className="text-xs text-[var(--muted)]">
          {provider?.verified_at && provider.status === "active"
            ? tr("Sau khi đổi giới hạn token, gọi thử lại model để dùng trong policy mới.", "After changing token limits, test the model again before using it in a new policy.")
            : tr("Xác minh và bật provider trước khi gọi thử lại model.", "Verify and enable the provider before testing the model again.")}
        </p>}
        <EditActions busy={state.busy} cancel={formProps.cancel} isNew={!model}
          canVerify={model ? !!provider?.verified_at && provider.status === "active" : canChooseModel} verifyLabel={tr("Gọi thử model", "Test model")} />
      </form>
      <Review state={state} />
    </div>
  );
}

function activePrice(model: CatalogModel, now: number) {
  return model.prices.reduce<CatalogModel["prices"][number] | undefined>((latest, entry) => {
    const starts = Date.parse(entry.effective_from);
    return starts <= now && (!latest || starts > Date.parse(latest.effective_from)) ? entry : latest;
  }, undefined);
}

function policyReadiness(model: CatalogModel, provider: Provider | undefined, now: number) {
  if (model.capabilities.chat === false) return tr("Model không hỗ trợ chat", "Model does not support chat");
  if (!model.enabled) return tr("Model đã tắt", "Model is disabled");
  const output = model.capabilities.max_output_tokens;
  if ("max_output_tokens" in model.capabilities && (typeof output !== "number" || !Number.isInteger(output) || output <= 0)) {
    return tr("Giới hạn token đầu ra không hợp lệ", "Invalid output token limit");
  }
  if (provider?.status !== "active") return tr("Provider chưa bật", "Provider is not enabled");
  if (!provider.secret_ref) return tr("Provider thiếu cấu hình kết nối", "Provider is missing connection settings");
  const price = activePrice(model, now);
  if (price?.price_in == null || price.price_out == null) return tr("Chưa có đủ giá đang hiệu lực", "Current prices are incomplete");
  if (!provider.verified_at) return tr("Provider chưa được xác minh", "Provider is not verified");
  if (!model.verified_at) return tr("Model chưa được gọi thử", "Model has not been tested");
  return null;
}

export function ModelsPanel({ models, providers, refresh, onSuccess }: PanelFeedback & {
  models: CatalogModel[]; providers: Provider[];
}) {
  const [selected, select] = useState<CatalogModel | null | undefined>();
  const [providerFilter, setProviderFilter] = useState("");
  const [readinessFilter, setReadinessFilter] = useState<"all" | "ready" | "not_ready">("all");
  const [search, setSearch] = useState("");
  const [metadataError, setMetadataError] = useState("");
  const [refreshing, setRefreshing] = useState<string>();
  const providersById = new Map(providers.map((provider) => [provider.id, provider]));
  const [checkedAt, setCheckedAt] = useState(0);
  const [routerCatalog, setRouterCatalog] = useState<RouterCatalog>();
  useEffect(() => {
    let live = true;
    f03Api.routerModels()
      .then((catalog) => { if (live) setRouterCatalog(catalog); })
      .catch(() => { if (live) setRouterCatalog({ available: false, provider_ids: [], api_models: [] }); });
    return () => { live = false; };
  }, [models]);
  useEffect(() => {
    const timer = window.setTimeout(() => setCheckedAt(Date.now()), 0);
    const refreshTime = window.setInterval(() => setCheckedAt(Date.now()), 30_000);
    return () => { window.clearTimeout(timer); window.clearInterval(refreshTime); };
  }, []);
  const canAddModel = providers.some((provider) => provider.verified_at && provider.status === "active");
  async function refreshMetadata(row: CatalogModel) {
    if (refreshing) return;
    setMetadataError("");
    setRefreshing(row.id);
    try {
      await f03Api.refreshModelMetadata(row.id, false);
      await refresh();
      onSuccess(tr(`Đã cập nhật metadata cho ${row.model_name}.`, `Refreshed metadata for ${row.model_name}.`));
    } catch (error) {
      setMetadataError(messageOf(error));
    } finally {
      setRefreshing(undefined);
    }
  }

  const query = search.trim().toLowerCase();
  const filteredModels = sortCatalogModels(query
    ? models.filter((row) => {
        const providerName = providersById.get(row.provider_id)?.name ?? "";
        return (
          (row.display_name ?? "").toLowerCase().includes(query) ||
          row.model_name.toLowerCase().includes(query) ||
          providerName.toLowerCase().includes(query)
        );
      })
    : models, routerCatalog);

  const filtered = filteredModels.filter((row) => {
    if (providerFilter && row.provider_id !== providerFilter) return false;
    if (checkedAt && readinessFilter !== "all") {
      const reason = policyReadiness(row, providersById.get(row.provider_id), checkedAt);
      if (readinessFilter === "ready" && reason !== null) return false;
      if (readinessFilter === "not_ready" && reason === null) return false;
    }
    return true;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-[var(--muted)]">
          {!canAddModel
            ? tr("Mở tab Providers, xác minh kết nối và bật ít nhất 1 provider để thêm model.", "Open Providers tab, verify and enable at least 1 provider to add models.")
            : tr("Cấu hình năng lực, đơn giá theo thời điểm và gọi thử xác minh trước khi đưa vào policy.", "Configure capabilities, versioned pricing, and verify test calls for routing policies.")}
        </p>
        <button className={btnPrimary} type="button" disabled={!canAddModel} onClick={() => select(null)}>
          + {tr("Thêm model", "Add model")}
        </button>
      </div>

      {metadataError && <ErrorNote message={metadataError} />}

      <FilterToolbar right={<span>{filtered.length} {tr("model", "models")}</span>}>
        <input
          type="search"
          aria-label={tr("Tìm model", "Search models")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={tr("Tìm model ID, display name hoặc provider…", "Search model ID, display name, or provider…")}
          className={`${ctrlCls} w-64`}
        />
        <select aria-label={tr("Nhà cung cấp", "Provider")} className={ctrlCls} value={providerFilter} onChange={(e) => setProviderFilter(e.target.value)}>
          <option value="">{tr("Mọi provider", "All providers")}</option>
          {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
        <select aria-label={tr("Trạng thái sẵn sàng", "Readiness")} className={ctrlCls} value={readinessFilter} onChange={(e) => setReadinessFilter(e.target.value as typeof readinessFilter)}>
          <option value="all">{tr("Mọi trạng thái", "All readiness")}</option>
          <option value="ready">{tr("Sẵn sàng cho policy", "Ready for policy")}</option>
          <option value="not_ready">{tr("Chưa sẵn sàng", "Not ready")}</option>
        </select>
      </FilterToolbar>

      <Card className="overflow-hidden p-0">
        <DataTable rows={filtered} rowKey={(row) => row.id} pageSize={8} pageSizeOptions={[5, 8, 15, 30]} empty={
          !models.length ? tr("Chưa có model.", "No models yet.") :
          query && !filteredModels.length ? (
            <span className="flex flex-col items-center gap-2 [overflow-wrap:anywhere]">
              {tr(`Không tìm thấy model khớp với '${search.trim()}'`, `No models match '${search.trim()}'`)}{" "}
              <button type="button" className="font-medium text-[var(--brand)] underline" onClick={() => setSearch("")}>{tr("Xóa tìm kiếm", "Clear search")}</button>
            </span>
          ) : tr("Không có model phù hợp với bộ lọc.", "No models match the filters.")
        } columns={[
          {
            header: "Model",
            cell: (row) => (
              <div>
                <div className="font-semibold text-[var(--ink)]">{row.display_name || row.model_name}</div>
                {row.display_name && row.display_name !== row.model_name && (
                  <div className="font-mono text-[11px] text-[var(--muted)]">{row.model_name}</div>
                )}
              </div>
            ),
          },
          {
            header: tr("Nhà cung cấp", "Provider"),
            cell: (row) => {
              const p = providersById.get(row.provider_id);
              return (
                <div>
                  <div className="font-medium">{p?.name ?? row.provider_id}</div>
                  <div className={`text-[11px] ${p?.verified_at ? "text-[var(--success)]" : "text-[var(--warning)]"}`}>
                    {p?.verified_at ? tr("Đã xác minh", "Verified") : tr("Chưa xác minh", "Not verified")}
                    {p?.credential_last4 ? ` · •••• ${p.credential_last4}` : ""}
                  </div>
                </div>
              );
            },
          },
          {
            header: tr("Năng lực & Giới hạn", "Capabilities & Limits"),
            cell: (row) => (
              <div className="flex flex-wrap gap-1">
                {row.context_limit && <StatusBadge tone="gray">{Math.round(row.context_limit / 1000)}k ctx</StatusBadge>}
                {typeof row.capabilities.max_output_tokens === "number" && (
                  <StatusBadge tone="gray">{Math.round(row.capabilities.max_output_tokens / 1000)}k out</StatusBadge>
                )}
                {row.capabilities.function_calling === true && <StatusBadge tone="green">{tr("Công cụ", "Tools")}</StatusBadge>}
                {row.capabilities.vision === true && <StatusBadge tone="green">{tr("Hình ảnh", "Vision")}</StatusBadge>}
                {row.capabilities.structured_output === true && <StatusBadge tone="green">JSON</StatusBadge>}
                {row.capabilities.reasoning === true && <StatusBadge tone="brand">{tr("Suy luận", "Reasoning")}</StatusBadge>}
              </div>
            ),
          },
          {
            header: tr("Giá đầu vào / đầu ra (USD / 1M token)", "Input / output price (USD / 1M tokens)"),
            className: "tabular-nums",
            cell: (row) => {
              const price = checkedAt ? activePrice(row, checkedAt) : row.prices[row.prices.length - 1];
              if (!price) return <span className="text-xs text-[var(--muted)]">{tr("Chưa có giá", "No price yet")}</span>;
              return (
                <div className="text-xs">
                  <div>
                    <strong>{price.price_in ?? "—"}</strong> / <strong>{price.price_out ?? "—"}</strong>
                  </div>
                  <div className="text-[11px] text-[var(--muted)]">
                    {dateFormat.format(new Date(price.effective_from))} · {row.prices.length} {tr("bản giá", "rev")}
                  </div>
                </div>
              );
            },
          },
          {
            header: tr("Trạng thái", "Status"),
            cell: (row) => {
              const provider = providersById.get(row.provider_id);
              const routeStatus = routerModelStatus(row, routerCatalog);
              const readiness = checkedAt ? policyReadiness(row, provider, checkedAt) : null;
              return (
                <div>
                  <div className="flex flex-wrap items-center gap-1">
                    <StatusBadge tone={readiness ? "amber" : "green"}>{readiness ? tr("Chưa sẵn sàng", "Not ready") : tr("Sẵn sàng", "Ready")}</StatusBadge>
                    <StatusBadge tone={routeStatus === "selectable" ? "green" : routeStatus === "checking" ? "gray" : "amber"}>
                      {routerModelLabel(routeStatus)}
                    </StatusBadge>
                    {!row.enabled && <StatusBadge tone="gray">{tr("Đã tắt", "Disabled")}</StatusBadge>}
                  </div>
                  {readiness && <div className="mt-1 text-[11px] text-[var(--muted)]">{readiness}</div>}
                </div>
              );
            },
          },
          {
            header: tr("Thao tác", "Actions"),
            className: "text-right",
            cell: (row) => (
              <div className="inline-flex items-center gap-1.5">
                <button className={`${btnGhost} h-7 px-2.5 text-xs`} type="button" aria-label={tr("Sửa model ", "Edit model ") + row.model_name} onClick={() => select(row)}>
                  {tr("Sửa", "Edit")}
                </button>
                <button className={`${btnGhost} h-7 px-2.5 text-xs`} type="button" disabled={!!refreshing} onClick={() => void refreshMetadata(row)}>
                  {refreshing === row.id ? tr("Đang tải…", "Refreshing…") : tr("Làm mới", "Refresh")}
                </button>
              </div>
            ),
          },
        ]} />
      </Card>

      {selected !== undefined && (
        <SlideOverDrawer
          title={selected ? tr("Sửa model: ", "Edit model: ") + (selected.display_name || selected.model_name) : tr("Thêm model mới", "Add new model")}
          subtitle={selected ? selected.model_name : tr("Chọn từ danh sách discovery hoặc nhập ID thủ công và gọi thử", "Choose from provider discovery or enter manually and run a test call")}
          size="lg"
          onClose={() => select(undefined)}
        >
          <ModelForm key={selected?.id ?? "new"} model={selected} models={models} providers={providers} refresh={refresh} cancel={() => select(undefined)} onSuccess={onSuccess} />
        </SlideOverDrawer>
      )}
    </div>
  );
}
