"use client";

import { useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { f03Api, messageOf, type CatalogModel, type PriceInput, type Provider } from "@/lib/f03Api";

const heading = "mb-4 flex flex-wrap items-center justify-between gap-3";
const fields = "grid gap-4 sm:grid-cols-2";
const label = "grid gap-1 text-sm font-medium";
const dateFormat = new Intl.DateTimeFormat("vi-VN", { dateStyle: "short", timeStyle: "short", timeZone: "UTC" });

function EditActions({ cancel, busy }: { cancel: () => void; busy: boolean }) {
  return <div className="flex justify-end gap-2">
    <button className={btnGhost} disabled={busy} type="button" onClick={cancel}>Hủy</button>
    <button className={btnPrimary} disabled={busy} type="submit">{busy ? "Đang lưu…" : "Lưu"}</button>
  </div>;
}

function ProviderForm({ provider, cancel, refresh }: { provider: Provider | null; cancel: () => void; refresh: () => Promise<void> }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const values = {
      name: String(form.get("name")).trim(),
      base_url: String(form.get("base_url")).trim(),
      secret_ref: String(form.get("secret_ref")).trim(),
      status: form.get("status") as Provider["status"],
    };
    setBusy(true);
    setError("");
    try {
      if (provider) await f03Api.editProvider(provider.id, values);
      else await f03Api.addProvider({ ...values, kind: form.get("kind") as Provider["kind"] });
      await refresh();
      cancel();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return <Card>
    <h2 className="mb-4 font-semibold">{provider ? "Sửa provider" : "Thêm provider"}</h2>
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={busy} className={fields}>
        <label className={label}>Tên provider<input className={input} name="name" defaultValue={provider?.name} maxLength={100} required /></label>
        <label className={label}>Base URL<input className={input} name="base_url" type="url" defaultValue={provider?.base_url} placeholder="https://api.example.com/v1" required /></label>
        <label className={label}>Secret reference<input className={input} name="secret_ref" pattern="[A-Z][A-Z0-9_]{0,127}" defaultValue={provider?.secret_ref} placeholder="GEMINI_API_KEY" autoComplete="off" required />
          <span className="text-xs text-[var(--muted)]">Tên biến môi trường trên backend.</span>
        </label>
        <label className={label}>Loại provider<select className={input} name="kind" defaultValue={provider?.kind ?? "external"} disabled={!!provider}>
          <option value="external">Bên ngoài</option><option value="internal">Nội bộ</option>
        </select></label>
        <label className={label}>Trạng thái<select className={input} name="status" defaultValue={provider?.status ?? "active"}>
          <option value="active">Đang bật</option><option value="disabled">Đã tắt</option>
        </select></label>
      </fieldset>
      <ErrorNote message={error} /><EditActions busy={busy} cancel={cancel} />
    </form>
  </Card>;
}

export function ProvidersPanel({ providers, refresh }: { providers: Provider[]; refresh: () => Promise<void> }) {
  const [selected, select] = useState<Provider | null | undefined>();
  return <div className="space-y-4">
    <Card>
      <div className={heading}><h2 className="font-semibold">Providers</h2>
        <button className={btnPrimary} type="button" onClick={() => select(null)}>Thêm provider</button></div>
      <DataTable rows={providers} rowKey={(row) => row.id} empty="Chưa có provider." columns={[
        { header: "Provider", cell: (row) => <><strong>{row.name}</strong><div className="break-all text-xs text-[var(--muted)]">{row.base_url}</div></> },
        { header: "Secret reference", cell: (row) => <code className="break-all">{row.secret_ref}</code> },
        { header: "Loại", cell: (row) => row.kind === "internal" ? "Nội bộ" : "Bên ngoài" },
        { header: "Trạng thái", cell: (row) => <StatusBadge tone={row.status === "active" ? "green" : "gray"}>{row.status === "active" ? "Đang bật" : "Đã tắt"}</StatusBadge> },
        { header: "Thao tác", cell: (row) => <button className={btnGhost} type="button" aria-label={`Sửa provider ${row.name}`} onClick={() => select(row)}>Sửa</button> },
      ]} />
    </Card>
    {selected !== undefined && <ProviderForm key={selected?.id ?? "new"} provider={selected} refresh={refresh} cancel={() => select(undefined)} />}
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
  return parsed as CatalogModel["capabilities"];
}

function ModelForm({ model, providers, cancel, refresh }: {
  model: CatalogModel | null; providers: Provider[]; cancel: () => void; refresh: () => Promise<void>;
}) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const context = String(form.get("context_limit") ?? "");
    setBusy(true);
    setError("");
    try {
      const data = {
        enabled: form.get("enabled") === "active",
        context_limit: context ? Number(context) : null,
        capabilities: capabilitiesFrom(form),
        price: priceFrom(form),
      };
      if (model) await f03Api.editModel(model.id, data);
      else await f03Api.addModel({
        ...data, provider_id: String(form.get("provider_id")), model_name: String(form.get("model_name")).trim(),
      });
      await refresh();
      cancel();
    } catch (reason) {
      setError(reason instanceof SyntaxError ? "Capabilities phải là JSON hợp lệ." : messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return <Card>
    <h2 className="mb-4 font-semibold">{model ? `Sửa ${model.model_name}` : "Thêm model"}</h2>
    <form className="space-y-4" onSubmit={submit}>
      <fieldset disabled={busy} className={fields}>
        <label className={label}>Provider<select className={input} name="provider_id" defaultValue={model?.provider_id ?? ""} required disabled={!!model}>
          <option value="">Chọn provider</option>
          {providers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select></label>
        <label className={label}>Model ID của provider<input className={input} name="model_name" defaultValue={model?.model_name} placeholder="gemini-3.5-flash-lite" required disabled={!!model} /></label>
        <label className={label}>Context limit<input className={input} name="context_limit" type="number" min="1" step="1" defaultValue={model?.context_limit ?? ""} /></label>
        <label className={label}>Trạng thái<select className={input} name="enabled" defaultValue={model?.enabled === false ? "disabled" : "active"}>
          <option value="active">Đang bật</option><option value="disabled">Đã tắt</option>
        </select></label>
        <label className={`${label} sm:col-span-2`}>Capabilities<textarea className={`${input} font-mono`} rows={3} name="capabilities" defaultValue={JSON.stringify(model?.capabilities ?? { chat: true }, null, 2)} /></label>
        <label className={label}>Giá input · USD/triệu token<input className={input} type="number" name="price_in" min="0" step="any" /></label>
        <label className={label}>Giá output · USD/triệu token<input className={input} type="number" name="price_out" min="0" step="any" /></label>
        <label className={label}>Hiệu lực từ (UTC)<input className={input} type="datetime-local" name="effective_from" /></label>
      </fieldset>
      <ErrorNote message={error} /><EditActions busy={busy} cancel={cancel} />
    </form>
  </Card>;
}

export function ModelsPanel({ models, providers, refresh }: {
  models: CatalogModel[]; providers: Provider[]; refresh: () => Promise<void>;
}) {
  const [selected, select] = useState<CatalogModel | null | undefined>();
  const providerNames = new Map(providers.map((provider) => [provider.id, provider.name]));

  return <div className="space-y-4">
    <Card>
      <div className={heading}><h2 className="font-semibold">Models</h2>
        <button className={btnPrimary} type="button" disabled={!providers.length} onClick={() => select(null)}>Thêm model</button></div>
      {!providers.length && <p className="text-sm text-[var(--muted)]">Thêm provider ở phần Providers trước.</p>}
      <DataTable rows={models} rowKey={(row) => row.id} empty="Chưa có model." columns={[
        { header: "Model", cell: (row) => <strong className="break-all">{row.model_name}</strong> },
        { header: "Provider", cell: (row) => providerNames.get(row.provider_id) ?? row.provider_id },
        { header: "Context limit", cell: (row) => row.context_limit ?? "—" },
        { header: "Trạng thái", cell: (row) => <StatusBadge tone={row.enabled ? "green" : "gray"}>{row.enabled ? "Đang bật" : "Đã tắt"}</StatusBadge> },
        { header: "Giá input / output", cell: (row) => row.prices.length ? <details>
          <summary className="cursor-pointer">Lịch sử giá ({row.prices.length})</summary>
          <ul className="space-y-1 py-2 text-xs">{row.prices.slice().reverse().map((p) => <li key={p.effective_from}>
            {p.price_in ?? "—"} / {p.price_out ?? "—"} USD · {dateFormat.format(new Date(p.effective_from))} UTC
          </li>)}</ul>
        </details> : "Chưa có giá" },
        { header: "Thao tác", cell: (row) => <div className="flex flex-wrap gap-2">
          <button className={btnGhost} type="button" aria-label={`Sửa model ${row.model_name}`} onClick={() => select(row)}>Sửa</button>
          <button className={btnGhost} type="button" disabled title="Cần tích hợp kết nối provider">Thử kết nối</button>
        </div> },
      ]} />
    </Card>
    {selected !== undefined && <ModelForm key={selected?.id ?? "new"} model={selected} providers={providers} refresh={refresh} cancel={() => select(undefined)} />}
  </div>;
}
