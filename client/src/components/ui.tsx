"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { Icon } from "./icons";

/** Khung trống thống nhất: icon, lời nhắn và một liên kết tới bước tiếp theo nếu có. */
export function EmptyState({ children, href, action }: { children: ReactNode; href?: string; action?: string }) {
  return (
    <div className="m-2 flex flex-col items-center gap-2 rounded-lg border border-dashed border-[var(--line)] px-4 py-8 text-center text-sm text-[var(--muted)]">
      <span className="grid h-10 w-10 place-items-center rounded-full bg-[var(--brand-soft)] text-[var(--brand)]"><Icon name="inbox" className="h-5 w-5" /></span>
      <div>{children}</div>
      {href && action && <Link href={href} className="font-medium text-[var(--ink)] underline underline-offset-4">{action}</Link>}
    </div>
  );
}

export const btn =
  "inline-flex items-center justify-center rounded-md px-3 py-2 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50";
export const btnPrimary = `${btn} bg-[var(--accent)] text-[var(--on-accent)] hover:bg-[var(--accent-hover)]`;
export const btnGhost = `${btn} border border-[var(--field-border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--soft)]`;
export const btnDanger = `${btn} border border-[var(--error)] text-[var(--error)] hover:bg-[var(--error-bg)]`;
export const input =
  "w-full rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)]";

const tones = {
  green: "bg-[var(--success-bg)] text-[var(--success)]",
  gray: "bg-[var(--neutral-bg)] text-[var(--neutral)]",
  red: "bg-[var(--error-bg)] text-[var(--error)]",
  amber: "bg-[var(--warning-bg)] text-[var(--warning)]",
} as const;

/** Tiêu đề trang thống nhất (giống PageHeader của LiteLLM): tên, mô tả ngắn, thao tác chính bên phải. */
export function PageHeader({ title, subtitle, children }: { title: string; subtitle?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-0.5 text-sm text-[var(--muted)]">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

/** Tab gạch chân (giống PageTabsList của LiteLLM), dùng để tách các khu vực lớn trong một trang. */
export function SegmentTabs<T extends string>({ value, options, onChange, label, panelIdPrefix, className = "" }: {
  value: T; options: readonly { id: T; label: string }[]; onChange: (id: T) => void; label: string;
  panelIdPrefix?: string; className?: string;
}) {
  return (
    <div role="tablist" aria-label={label} className={`flex flex-wrap gap-5 border-b border-[var(--line)] text-sm ${className}`}
      onKeyDown={(event) => {
        if (!panelIdPrefix) return;
        const index = options.findIndex((option) => option.id === value);
        let next: number;
        switch (event.key) {
          case "ArrowLeft": next = (index + options.length - 1) % options.length; break;
          case "ArrowRight": next = (index + 1) % options.length; break;
          case "Home": next = 0; break;
          case "End": next = options.length - 1; break;
          default: return;
        }
        event.preventDefault();
        onChange(options[next].id);
        event.currentTarget.querySelectorAll<HTMLButtonElement>("button")[next]?.focus();
      }}>
      {options.map((o) => (
        <button key={o.id} type="button" role="tab" aria-selected={o.id === value} onClick={() => onChange(o.id)}
          id={panelIdPrefix && `${panelIdPrefix}-${o.id}-tab`}
          aria-controls={panelIdPrefix && `${panelIdPrefix}-${o.id}`}
          tabIndex={panelIdPrefix ? (o.id === value ? 0 : -1) : undefined}
          className={`-mb-px min-h-10 border-b-2 px-0.5 ${o.id === value ? "border-[var(--brand)] font-semibold text-[var(--ink)]" : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function StatusBadge({ tone, children }: { tone: keyof typeof tones; children: ReactNode }) {
  return <span className={`inline-block rounded-full px-2 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 ${className}`}>{children}</section>;
}

export function ErrorNote({ message }: { message: string }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-md border border-[var(--error)] bg-[var(--error-bg)] px-3 py-2 text-sm text-[var(--error)]">
      {message}
    </p>
  );
}

export type Column<T> = { header: string; cell: (row: T) => ReactNode; className?: string };

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  empty,
  onRowClick,
  selectedKey,
}: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty: ReactNode;
  onRowClick?: (row: T) => void;
  selectedKey?: string;
}) {
  if (!rows.length) return <EmptyState>{empty}</EmptyState>;
  return (
    <div className="overflow-x-auto">
      <table className="min-w-full whitespace-nowrap text-left text-sm">
        <thead>
          <tr className="border-b border-[var(--line)] bg-[var(--canvas)] text-[11px] uppercase tracking-wide text-[var(--muted)]">
            {columns.map((c) => (
              <th key={c.header} className={`px-4 py-2.5 font-semibold ${c.className ?? ""}`}>
                {c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            const key = rowKey(row);
            return (
              <tr
                key={key}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                className={`border-b border-[var(--line)] last:border-0 ${onRowClick ? "cursor-pointer hover:bg-[var(--soft)]" : ""} ${selectedKey === key ? "bg-[var(--soft)]" : ""}`}
              >
                {columns.map((c) => (
                  <td key={c.header} className={`px-4 py-3 ${c.className ?? ""}`}>
                    {c.cell(row)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose?: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onKeyDown={(e) => e.key === "Escape" && onClose?.()}>
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-lg rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 shadow-2xl">
        <h2 className="mb-3 text-lg font-semibold">{title}</h2>
        {children}
      </div>
    </div>
  );
}

export function ConfirmDialog({
  title,
  message,
  confirmLabel,
  busy,
  onConfirm,
  onCancel,
}: {
  title: string;
  message: string;
  confirmLabel: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  return (
    <Modal title={title} onClose={onCancel}>
      <p className="mb-4 text-sm text-[var(--muted)]">{message}</p>
      <div className="flex justify-end gap-2">
        <button className={btnGhost} onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button className={btnDanger} onClick={onConfirm} disabled={busy}>
          {busy ? "..." : confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
