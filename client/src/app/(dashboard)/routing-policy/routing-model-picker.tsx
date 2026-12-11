"use client";

import { useEffect, useId, useRef, useState } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { input } from "@/components/ui";
import type { CatalogModel } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";

const iconButton = "grid size-8 shrink-0 place-items-center rounded-md text-xl leading-none text-[var(--muted)] hover:bg-[var(--soft)] hover:text-[var(--ink)] focus-visible:outline-2 focus-visible:outline-[var(--brand)]";

function modelLabel(model: CatalogModel) {
  return model.display_name || model.model_name;
}

export function RoutingModelPicker({ models, selectedIds, onAdd, onRemove }: {
  models: CatalogModel[];
  selectedIds: string[];
  onAdd: (id: string) => void;
  onRemove: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const pickerId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const names = useDisplayNames();
  const selected = new Set(selectedIds);
  const available = models.filter((model) => model.enabled && !selected.has(model.id));
  const query = search.trim().toLocaleLowerCase();
  const matches = available.filter((model) =>
    [modelLabel(model), model.model_name, model.provider_id, names.model(model.id)]
      .some((value) => value.toLocaleLowerCase().includes(query)),
  );

  useEffect(() => {
    if (open) searchRef.current?.focus();
  }, [open]);

  function closePicker() {
    setOpen(false);
    setSearch("");
    triggerRef.current?.focus();
  }

  function addModel(id: string) {
    onAdd(id);
    setSearch("");
    searchRef.current?.focus();
  }

  return (
    <fieldset className="min-w-0 space-y-3 rounded-xl border border-[var(--line)] p-4">
      <legend className="px-1 text-sm font-semibold">{tr("Model định tuyến", "Routing models")}</legend>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="text-sm text-[var(--muted)]">
          {selectedIds.length
            ? tr(`${selectedIds.length} model đã thêm`, `${selectedIds.length} models added`)
            : tr("Dùng tất cả model đang bật", "Use all enabled models")}
        </p>
        <button
          ref={triggerRef}
          type="button"
          className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-[var(--brand)]/30 bg-[var(--brand-soft)] px-3 text-sm font-semibold text-[var(--brand)] hover:border-[var(--brand)]"
          aria-expanded={open}
          aria-controls={open ? pickerId : undefined}
          onClick={() => open ? closePicker() : setOpen(true)}
        >
          <span aria-hidden="true" className="text-lg leading-none">+</span>
          {tr("Thêm model", "Add model")}
        </button>
      </div>

      {selectedIds.length > 0 ? (
        <ul aria-label={tr("Model đã thêm", "Added models")} className="flex flex-wrap gap-2">
          {selectedIds.map((id) => {
            const model = models.find((item) => item.id === id);
            const label = model ? modelLabel(model) : id;
            return (
              <li key={id} className="flex max-w-full items-center gap-2 rounded-lg border border-[var(--line)] bg-[var(--canvas)] py-0.5 pl-2.5 pr-0.5 text-sm">
                <span className="min-w-0 break-all">{label}
                  {!model?.enabled && <span className="ml-2 text-xs text-[var(--muted)]">
                    {tr("Không khả dụng", "Unavailable")}
                  </span>}
                </span>
                <button
                  type="button"
                  className={iconButton}
                  aria-label={tr(`Gỡ ${label}`, `Remove ${label}`)}
                  onClick={() => {
                    onRemove(id);
                    (open ? searchRef : triggerRef).current?.focus();
                  }}
                >
                  <span aria-hidden="true">×</span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-xs text-[var(--muted)]">
          {tr("Thêm model để giới hạn lựa chọn của IRT Router.", "Add models to limit the IRT Router’s choices.")}
        </p>
      )}

      {open && (
        <section
          id={pickerId}
          aria-labelledby={`${pickerId}-heading`}
          className="max-w-lg rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-sm"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.stopPropagation();
              closePicker();
            }
          }}
        >
          <div className="grid gap-2 px-3 pb-3 pt-2">
            <div className="flex items-center justify-between gap-2">
              <h3 id={`${pickerId}-heading`} className="text-sm font-semibold">{tr("Thêm model", "Add model")}</h3>
              <button type="button" className={iconButton} aria-label={tr("Đóng danh sách model", "Close model list")} onClick={closePicker}>
                <span aria-hidden="true">×</span>
              </button>
            </div>
            <label className="grid gap-1 text-xs text-[var(--muted)]">
              {tr("Tìm model hoặc provider", "Search models or providers")}
              <input
                ref={searchRef}
                type="search"
                className={`${input} min-h-10 text-base sm:text-sm`}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") event.preventDefault();
                }}
              />
            </label>
          </div>
          {matches.length > 0 ? (
            <ul aria-label={tr("Model chưa thêm", "Available models")} className="max-h-60 space-y-0.5 overflow-auto border-t border-[var(--line)] p-2">
              {matches.map((model) => {
                const label = modelLabel(model);
                const metadata = names.model(model.id);
                const details = metadata === model.id ? model.provider_id : metadata.replace(`${label} · `, "");
                return (
                  <li key={model.id}>
                    <button
                      type="button"
                      aria-label={tr(`Thêm ${label}`, `Add ${label}`)}
                      className="flex min-h-11 w-full items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-left hover:bg-[var(--brand-soft)] focus-visible:outline-inset"
                      onClick={() => addModel(model.id)}
                    >
                      <span className="min-w-0 break-words">
                        <span className="block text-sm font-medium">{label}</span>
                        <span className="block text-xs text-[var(--muted)]">{details}</span>
                      </span>
                      <span aria-hidden="true" className="shrink-0 text-lg text-[var(--brand)]">+</span>
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p role="status" className="border-t border-[var(--line)] px-3 py-3 text-sm text-[var(--muted)]">
              {available.length
                ? tr("Không tìm thấy model phù hợp.", "No matching models.")
                : tr("Không còn model có thể thêm.", "No more models to add.")}
            </p>
          )}
        </section>
      )}
    </fieldset>
  );
}
