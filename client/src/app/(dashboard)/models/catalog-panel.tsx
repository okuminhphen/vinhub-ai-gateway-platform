"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { ApiClientError } from "@/lib/f02Api";
import { f03Api, messageOf, type CatalogModel, type PriceInput, type Provider } from "@/lib/f03Api";

const heading = "mb-4 flex flex-wrap items-center justify-between gap-3";
const fields = "grid gap-4 sm:grid-cols-2";
const label = "grid gap-1 text-sm font-medium";
const dateFormat = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short", timeZone: "UTC" });
const vendors = {
  openai: { label: "OpenAI", base_url: "https://api.openai.com/v1", secret_ref: "OPENAI_API_KEY" },
  gemini: { label: "Gemini", base_url: "https://generativelanguage.googleapis.com/v1beta", secret_ref: "GEMINI_API_KEY" },
  groq: { label: "Groq", base_url: "https://api.groq.com/openai/v1", secret_ref: "GROQ_API_KEY" },
};
type Vendor = keyof typeof vendors;
type FormProps = { cancel: () => void; refresh: () => Promise<void>; onVerified: (message: string) => void };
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
  base_url: "Nhà cung cấp",
  secret_ref: "Kết nối provider",
  api_key: "API key",
  provider_id: "Provider",
  model_name: "Model ID",
  context_limit: "Giới hạn context",
  "capabilities.max_output_tokens": "Giới hạn token đầu ra",
  price: "Giá",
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

function useCatalogSave({ refresh, cancel, onVerified }: FormProps) {
  const [review, setReview] = useState<Verification>();
  const [error, setError] = useState<FormError>();
  const [busy, setBusy] = useState(false);

  async function save(submit: () => Promise<unknown>, successMessage?: string) {
    setError(undefined);
    setBusy(true);
    try {
      await submit();
      await refresh();
      cancel();
      if (successMessage) onVerified(successMessage);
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
    className="m-auto max-h-[90vh] w-[calc(100%-2rem)] max-w-lg overflow-y-auto rounded-xl bg-[var(--surface)] p-5 text-[var(--ink)] shadow-xl backdrop:bg-black/40"
    onCancel={(event) => { event.preventDefault(); if (!busy) onBack(); }}>
    <h2 id="catalog-review-title" className="mb-4 text-lg font-semibold">{review.title}</h2>
    <dl className="mb-4 grid grid-cols-[minmax(0,1fr)_minmax(0,2fr)] gap-2 text-sm">
      {review.summary.map(([name, value]) => <div key={name} className="contents">
        <dt className="text-[var(--muted)]">{name}</dt><dd className="break-words font-medium">{value}</dd>
      </div>)}
    </dl>
    {busy && <p role="status" className="text-sm">{review.pendingLabel}</p>}
    <ErrorNote message={error?.message ? `${review.title} thất bại. ${error.message}` : ""} />
    <div className="mt-4 flex flex-wrap justify-end gap-2">
      <button className={btnGhost} disabled={busy} type="button" onClick={onBack}>Quay lại chỉnh sửa</button>
      <button className={btnPrimary} disabled={busy || !!(error && !error.retryable)} type="button" onClick={onConfirm}>
        {busy ? review.pendingLabel : error ? "Thử lại và lưu" : review.submitLabel}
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
  return <div className="flex flex-wrap justify-end gap-2">
    <button className={btnGhost} disabled={busy} type="button" onClick={cancel}>Hủy</button>
    {!isNew && <button className={btnGhost} disabled={busy} type="submit">{busy ? "Đang lưu…" : "Lưu chỉnh sửa"}</button>}
    <button className={btnPrimary} disabled={busy || !canVerify} type="submit" name="intent" value="verify">
      {verifyLabel}
    </button>
  </div>;
}

function ProviderForm({ provider, ...formProps }: FormProps & { provider: Provider | null }) {
  const state = useCatalogSave(formProps);
  const existingVendor = (Object.keys(vendors) as Vendor[]).find((key) =>
    vendors[key].base_url === provider?.base_url,
  );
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
      void state.save(() => f03Api.editProvider(provider.id, values));
      return;
    }
    if (!connection || !canVerify) return;
    const binding = { ...values, base_url: connection.base_url, api_key: apiKey || undefined };
    state.setReview({
      title: "Xác minh kết nối provider",
      summary: [
        ["Nhà cung cấp", connection.label], ["Tên hiển thị", name],
        ["Endpoint chính thức", connection.base_url],
        ["API key", apiKey ? `•••• ${apiKey.slice(-4)}`
          : provider?.credential_last4 ? `•••• ${provider.credential_last4}` : "Dùng cấu hình server"],
        ...(provider ? [["Các model liên quan", "Cần gọi thử lại để dùng trong policy mới."] as [string, string]] : []),
      ],
      submitLabel: "Xác minh và lưu",
      pendingLabel: "Đang xác minh kết nối…",
      successMessage: `Đã xác minh kết nối và lưu provider ${name}.`,
      submit: () => provider
        ? f03Api.editProvider(provider.id, { ...binding, verify: true })
        : f03Api.addProvider({ ...binding, secret_ref: connection.secret_ref, kind: "external" }),
    });
  }

  return <Card>
    <h2 className="mb-4 font-semibold">{provider ? "Sửa provider" : "Thêm provider"}</h2>
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={state.busy} className={fields}>
        <label className={label}>Nhà cung cấp
          <select className={input} value={vendor} disabled={provider?.kind === "internal"} required={!provider}
            onChange={(event) => setVendor(event.target.value as Vendor | "")}>
            <option value="" disabled>{provider ? "Cấu hình hiện có" : "Chọn nhà cung cấp"}</option>
            {Object.entries(vendors).map(([id, option]) => <option key={id} value={id}>{option.label}</option>)}
          </select>
        </label>
        <label className={label}>Tên hiển thị<input className={input} name="name" defaultValue={provider?.name} maxLength={100} required /></label>
        {connection && <div className="grid gap-1 sm:col-span-2">
          <p className="break-all text-sm">Endpoint chính thức <code>{connection.base_url}</code></p>
          <label className={label}>{provider ? "Thay API key" : "API key"}
            <input className={input} type="password" name="api_key" autoComplete="new-password"
              minLength={12} maxLength={512} required={keyRequired}
              placeholder={provider?.credential_last4 ? `•••• ${provider.credential_last4}` : undefined} />
          </label>
          {provider && <p className="text-sm text-[var(--muted)]">Để trống để dùng key hiện tại.</p>}
        </div>}
        <label className={label}>Trạng thái<select className={input} name="status" defaultValue={provider?.status ?? "active"}>
          <option value="active">Đang bật</option><option value="disabled">Đã tắt</option>
        </select></label>
      </fieldset>
      <EditActions busy={state.busy} cancel={formProps.cancel} isNew={!provider} canVerify={canVerify} verifyLabel="Xác minh kết nối" />
    </form>
    <Review state={state} />
  </Card>;
}

function VerificationBadge({ verifiedAt }: { verifiedAt: string | null }) {
  return <span className="whitespace-nowrap" title={verifiedAt ? dateFormat.format(new Date(verifiedAt)) + " UTC" : undefined}>
    <StatusBadge tone={verifiedAt ? "green" : "amber"}>{verifiedAt ? "Đã xác minh" : "Chưa xác minh"}</StatusBadge>
  </span>;
}

export function ProvidersPanel({ providers, refresh }: { providers: Provider[]; refresh: () => Promise<void> }) {
  const [selected, select] = useState<Provider | null | undefined>();
  const [notice, setNotice] = useState("");
  return <div className="space-y-4">
    <Card>
      <div id="catalog-providers" className={heading}><h2 className="font-semibold">Providers</h2>
        <button className={btnPrimary} type="button" onClick={() => select(null)}>Thêm provider</button></div>
      {notice && <p role="status" className="mb-3 text-sm">{notice}</p>}
      <DataTable rows={providers} rowKey={(row) => row.id} empty="Chưa có provider." columns={[
        { header: "Provider", cell: (row) => <><strong>{row.name}</strong><div className="break-all text-xs text-[var(--muted)]">{row.base_url}</div></> },
        { header: "API key", className: "whitespace-nowrap", cell: (row) =>
          row.credential_last4 ? <code>•••• {row.credential_last4}</code> : "Cấu hình server" },
        { header: "Trạng thái", cell: (row) => <StatusBadge tone={row.status === "active" ? "green" : "gray"}>{row.status === "active" ? "Đang bật" : "Đã tắt"}</StatusBadge> },
        { header: "Xác minh", cell: (row) => <VerificationBadge verifiedAt={row.verified_at} /> },
        { header: "Thao tác", cell: (row) => <button className={btnGhost} type="button" aria-label={"Sửa provider " + row.name} onClick={() => select(row)}>Sửa</button> },
      ]} />
    </Card>
    {selected !== undefined && <ProviderForm key={selected?.id ?? "new"} provider={selected} refresh={refresh} cancel={() => select(undefined)} onVerified={setNotice} />}
  </div>;
}

function priceFrom(form: FormData): PriceInput | undefined {
  const price_in = String(form.get("price_in") ?? "");
  const price_out = String(form.get("price_out") ?? "");
  const effective = String(form.get("effective_from") ?? "");
  if (!price_in && !price_out && !effective) return undefined;
  if (!price_in || !price_out) throw new Error("Nhập cả giá input và giá output.");
  return { price_in, price_out, ...(effective ? { effective_from: new Date(effective + "Z").toISOString() } : {}) };
}

function capabilitiesFrom(form: FormData): CatalogModel["capabilities"] {
  const parsed: unknown = JSON.parse(String(form.get("capabilities") || "{}"));
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    throw new Error("Capabilities phải là một đối tượng JSON.");
  }
  const capabilities = parsed as CatalogModel["capabilities"];
  delete capabilities.max_output_tokens;
  const output = form.get("max_output_tokens");
  if (output) capabilities.max_output_tokens = Number(output);
  return capabilities;
}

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
  const existingCapabilities = { ...(model?.capabilities ?? { chat: true }) };
  const defaultOutput = existingCapabilities.max_output_tokens;
  delete existingCapabilities.max_output_tokens;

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
        void state.save(() => f03Api.editModel(model.id, data));
        return;
      }
      const selectedProvider = provider ?? eligible.find((p) => p.id === form.get("provider_id"));
      if (!selectedProvider) return;
      const name = model?.model_name ?? String(form.get("model_name")).trim();
      const price = data.price ?? model?.prices.slice().reverse().find((row) => new Date(row.effective_from) <= new Date());
      state.setReview({
        title: "Xác minh model",
        summary: [
          ["Provider", selectedProvider.name],
          ["Model ID", name],
          ["Giới hạn context", String(data.context_limit ?? "Chưa cấu hình")],
          ["Token đầu ra", String(data.capabilities.max_output_tokens ?? "Chưa cấu hình")],
          ["Giá input / output", price ? [price.price_in, price.price_out].join(" / ") + " USD/triệu token" : "Chưa cấu hình"],
        ],
        submitLabel: "Gọi thử và lưu",
        pendingLabel: "Đang gọi thử model…",
        successMessage: `Đã gọi thử và lưu model ${name}.`,
        submit: () => model
          ? f03Api.editModel(model.id, { ...data, verify: true })
          : f03Api.addModel({ ...data, provider_id: selectedProvider.id, model_name: name }),
      });
    } catch (reason) {
      state.setError(describeError(reason instanceof SyntaxError ? new Error("Capabilities phải là JSON hợp lệ.") : reason));
    }
  }

  return <Card>
    <h2 className="mb-4 font-semibold">{model ? "Sửa " + model.model_name : "Thêm model"}</h2>
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={state.busy} className={fields}>
        <label className={label}>Provider đã xác minh<select className={input} name="provider_id" value={providerId} required disabled={!!model}
          onChange={(event) => { setProviderId(event.target.value); setManualId(false); }}>
          <option value="">Chọn provider</option>
          {(provider ? [provider] : eligible).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></label>
        <div className="space-y-2">
          {model || manualId ? <label className={label}>Model ID của provider
            <input key={providerId} className={input} name="model_name" defaultValue={model?.model_name}
              placeholder="gpt-5-nano" required disabled={!!model} />
          </label> : <label className={label}>Model ID của provider
            <select key={providerId} className={input} name="model_name" defaultValue="" required disabled={!options.length}>
              <option value="">{providerId ? "Chọn model" : "Chọn provider trước"}</option>
              {options.map(({ id }) => <option key={id} value={id}>{id}</option>)}
            </select>
          </label>}
          {!model && providerId && !manualId && <>
            {!result && <p role="status" className="text-sm text-[var(--muted)]">Đang tải model từ provider…</p>}
            {result && "error" in result && <>
              <ErrorNote message={result.error} />
              <button className={btnGhost} type="button" onClick={() => setReload((count) => count + 1)}>Tải lại danh sách</button>
            </>}
            {result && "items" in result && !options.length && <p className="text-sm text-[var(--muted)]">Không có model mới trong danh sách.</p>}
          </>}
          {!model && providerId && <button className={btnGhost} type="button" onClick={() => setManualId((value) => !value)}>
            {manualId ? "Chọn từ danh sách" : "Nhập ID thủ công"}
          </button>}
        </div>
        <label className={label}>Giới hạn context<input className={input} name="context_limit" type="number" min="1" step="1" defaultValue={model?.context_limit ?? ""} required={!model} /></label>
        <label className={label}>Giới hạn token đầu ra<input className={input} name="max_output_tokens" type="number" min="1" step="1" defaultValue={typeof defaultOutput === "number" ? defaultOutput : ""} required={!model} /></label>
        <label className={label}>Giá input · USD/triệu token<input className={input} type="number" name="price_in" min="0" step="any" required={!model} /></label>
        <label className={label}>Giá output · USD/triệu token<input className={input} type="number" name="price_out" min="0" step="any" required={!model} /></label>
        <label className={label}>Hiệu lực từ (UTC)<input className={input} type="datetime-local" name="effective_from" /></label>
        <label className={label}>Trạng thái<select className={input} name="enabled" defaultValue={model?.enabled === false ? "disabled" : "active"}>
          <option value="active">Đang bật</option><option value="disabled">Đã tắt</option>
        </select></label>
        <label className={label + " sm:col-span-2"}>Capabilities<textarea className={input + " font-mono"} rows={3} name="capabilities" defaultValue={JSON.stringify(existingCapabilities, null, 2)} /></label>
      </fieldset>
      {model && <p className="text-sm text-[var(--muted)]">
        {provider?.verified_at && provider.status === "active"
          ? "Sau khi đổi giới hạn token, gọi thử lại model để dùng trong policy mới."
          : "Xác minh và bật provider trước khi gọi thử lại model."}
      </p>}
      <EditActions busy={state.busy} cancel={formProps.cancel} isNew={!model}
        canVerify={model ? !!provider?.verified_at && provider.status === "active" : canChooseModel} verifyLabel="Gọi thử model" />
    </form>
    <Review state={state} />
  </Card>;
}

function policyReadiness(model: CatalogModel, provider: Provider | undefined, now: number) {
  if (model.capabilities.chat === false) return "Model không hỗ trợ chat";
  if (!model.enabled) return "Model đã tắt";
  const output = model.capabilities.max_output_tokens;
  if ("max_output_tokens" in model.capabilities && (typeof output !== "number" || !Number.isInteger(output) || output <= 0)) {
    return "Giới hạn token đầu ra không hợp lệ";
  }
  if (provider?.status !== "active") return "Provider chưa bật";
  if (!provider.secret_ref) return "Provider thiếu cấu hình kết nối";
  const price = model.prices.reduce<CatalogModel["prices"][number] | undefined>((latest, entry) => {
    const starts = Date.parse(entry.effective_from);
    return starts <= now && (!latest || starts > Date.parse(latest.effective_from)) ? entry : latest;
  }, undefined);
  if (price?.price_in == null || price.price_out == null) return "Chưa có đủ giá đang hiệu lực";
  if (!provider.verified_at) return "Provider chưa được xác minh";
  if (!model.verified_at) return "Model chưa được gọi thử";
  return null;
}

export function ModelsPanel({ models, providers, refresh }: {
  models: CatalogModel[]; providers: Provider[]; refresh: () => Promise<void>;
}) {
  const [selected, select] = useState<CatalogModel | null | undefined>();
  const [notice, setNotice] = useState("");
  const providersById = new Map(providers.map((provider) => [provider.id, provider]));
  const [checkedAt, setCheckedAt] = useState(0);
  useEffect(() => {
    const timer = window.setTimeout(() => setCheckedAt(Date.now()), 0);
    const refreshTime = window.setInterval(() => setCheckedAt(Date.now()), 30_000);
    return () => { window.clearTimeout(timer); window.clearInterval(refreshTime); };
  }, []);
  const canAddModel = providers.some((provider) => provider.verified_at && provider.status === "active");

  return <div className="space-y-4">
    <Card>
      <div className={heading}><h2 className="font-semibold">Models</h2>
        <button className={btnPrimary} type="button" disabled={!canAddModel} onClick={() => select(null)}>Thêm model</button></div>
      {!canAddModel && <p className="text-sm text-[var(--muted)]">
        Mở <a href="#catalog-providers" className="underline">Providers</a>, chọn Sửa rồi xác minh kết nối và bật provider để thêm model.
      </p>}
      {notice && <p role="status" className="mb-3 text-sm">{notice}</p>}
      <DataTable rows={models} rowKey={(row) => row.id} empty="Chưa có model." columns={[
        { header: "Model", cell: (row) => <strong className="break-all">{row.model_name}</strong> },
        { header: "Provider", cell: (row) => providersById.get(row.provider_id)?.name ?? row.provider_id },
        { header: "Token đầu ra", className: "whitespace-nowrap", cell: (row) => typeof row.capabilities.max_output_tokens === "number" ? row.capabilities.max_output_tokens : "—" },
        { header: "Trạng thái", cell: (row) => <StatusBadge tone={row.enabled ? "green" : "gray"}>{row.enabled ? "Đang bật" : "Đã tắt"}</StatusBadge> },
        { header: "Xác minh", cell: (row) => <VerificationBadge verifiedAt={row.verified_at} /> },
        { header: "Policy mới", cell: (row) => {
          if (!checkedAt) return "Đang kiểm tra…";
          const reason = policyReadiness(row, providersById.get(row.provider_id), checkedAt);
          return <><StatusBadge tone={reason ? "amber" : "green"}>{reason ? "Chưa sẵn sàng" : "Sẵn sàng"}</StatusBadge>
            {reason && <div className="mt-1 text-xs text-[var(--muted)]">{reason}</div>}</>;
        } },
        { header: "Giá input / output", className: "whitespace-nowrap", cell: (row) => row.prices.length ? <details>
          <summary className="cursor-pointer">Lịch sử giá ({row.prices.length})</summary>
          <ul className="space-y-1 py-2 text-xs">{row.prices.slice().reverse().map((p) => <li key={p.effective_from}>
            {p.price_in ?? "—"} / {p.price_out ?? "—"} USD · {dateFormat.format(new Date(p.effective_from))} UTC
          </li>)}</ul>
        </details> : "Chưa có giá" },
        { header: "Thao tác", cell: (row) => <button className={btnGhost} type="button" aria-label={"Sửa model " + row.model_name} onClick={() => select(row)}>Sửa</button> },
      ]} />
    </Card>
    {selected !== undefined && <ModelForm key={selected?.id ?? "new"} model={selected} models={models} providers={providers} refresh={refresh} cancel={() => select(undefined)} onVerified={setNotice} />}
  </div>;
}
