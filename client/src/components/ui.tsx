"use client";

import Link from "next/link";
import { Fragment, useEffect, useId, useState, type ReactNode } from "react";
import { tr } from "../lib/i18n";
import { Icon } from "./icons";

/** Khung trống thống nhất: icon, lời nhắn và một liên kết tới bước tiếp theo nếu có. */
export function EmptyState({ children, href, action }: { children: ReactNode; href?: string; action?: string }) {
  return (
    <div className="m-2 flex flex-col items-center gap-2 rounded-xl border border-dashed border-[var(--line)] px-4 py-8 text-center text-sm text-[var(--muted)]">
      <span className="grid h-10 w-10 place-items-center rounded-full bg-[var(--brand-soft)] text-[var(--brand)]">
        <Icon name="inbox" className="h-5 w-5" />
      </span>
      <div>{children}</div>
      {href && action && (
        <Link href={href} className="font-medium text-[var(--brand)] underline underline-offset-4">
          {action}
        </Link>
      )}
    </div>
  );
}

export const btn =
  "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 min-h-[34px] text-sm font-medium transition cursor-pointer disabled:cursor-not-allowed disabled:opacity-50";
export const btnPrimary = `${btn} bg-[var(--brand)] font-semibold text-[var(--on-brand)] hover:brightness-110 shadow-[var(--shadow-xs)]`;
export const btnGhost = `${btn} border border-[var(--line)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--soft)] shadow-[var(--shadow-xs)]`;
export const btnDanger = `${btn} border border-[var(--error)]/40 bg-[var(--surface)] text-[var(--error)] hover:bg-[var(--error-bg)]`;
export const input =
  "w-full rounded-lg border border-[var(--line)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] transition focus:border-[var(--brand)] focus:outline-none";

const tones = {
  green: "bg-[var(--success-bg)] text-[var(--success)]",
  gray: "bg-[var(--neutral-bg)] text-[var(--neutral)]",
  red: "bg-[var(--error-bg)] text-[var(--error)]",
  amber: "bg-[var(--warning-bg)] text-[var(--warning)]",
  brand: "bg-[var(--brand-soft)] text-[var(--brand)]",
} as const;

/** Tiêu đề trang thống nhất (giống PageHeader của LiteLLM): tên, mô tả ngắn, thao tác chính bên phải. */
export function PageHeader({ title, subtitle, children }: { title: string; subtitle?: string; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-0.5 text-xs sm:text-sm text-[var(--muted)]">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </div>
  );
}

/** Thanh công cụ lọc gọn theo pattern DataTableToolbar của LiteLLM. */
export function FilterToolbar({ children, right, className = "" }: { children: ReactNode; right?: ReactNode; className?: string }) {
  return (
    <div className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-3 shadow-[var(--shadow-xs)] ${className}`}>
      <div className="flex flex-wrap items-center gap-2 min-w-0 flex-1">{children}</div>
      {right && <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--muted)]">{right}</div>}
    </div>
  );
}

/** Tab gạch chân (giống PageTabsList của LiteLLM), dùng để tách các khu vực lớn trong một trang. */
export function SegmentTabs<T extends string>({ value, options, onChange, label, panelIdPrefix, className = "" }: {
  value: T; options: readonly { id: T; label: string }[]; onChange: (id: T) => void; label: string;
  panelIdPrefix?: string; className?: string;
}) {
  return (
    <div role="tablist" aria-label={label} className={`flex flex-wrap gap-6 border-b border-[var(--line)] text-sm ${className}`}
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
          className={`-mb-px min-h-10 cursor-pointer border-b-2 px-0.5 transition ${o.id === value ? "border-[var(--brand)] font-semibold text-[var(--ink)]" : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"}`}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function StatusBadge({ tone, children }: { tone: keyof typeof tones; children: ReactNode }) {
  return <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold leading-5 ${tones[tone]}`}>{children}</span>;
}

export function Card({ children, className = "" }: { children: ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)] ${className}`}>{children}</section>;
}

export function ErrorNote({ message }: { message: string }) {
  if (!message) return null;
  return (
    <p role="alert" className="rounded-lg border border-[var(--error)]/40 bg-[var(--error-bg)] px-3 py-2 text-sm text-[var(--error)]">
      {message}
    </p>
  );
}

export type Column<T> = { header: string; cell: (row: T) => ReactNode; className?: string };

export function PaginationBar({
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions = [5, 10, 20, 50],
}: {
  page: number;
  pageSize: number;
  total: number;
  onPageChange: (page: number) => void;
  onPageSizeChange?: (size: number) => void;
  pageSizeOptions?: number[];
}) {
  if (total === 0 || pageSize <= 0) return null;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  const safePage = Math.min(Math.max(1, page), totalPages);
  if (totalPages === 1 && (!onPageSizeChange || total <= Math.min(...pageSizeOptions))) {
    return null;
  }
  const start = (safePage - 1) * pageSize + 1;
  const end = Math.min(total, safePage * pageSize);

  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[var(--line)] pt-3 text-xs text-[var(--muted)]">
      <span>
        {tr(`Hiển thị ${start}–${end} / ${total}`, `Showing ${start}–${end} of ${total}`)}
      </span>
      <div className="flex flex-wrap items-center gap-2">
        {onPageSizeChange && (
          <label className="inline-flex items-center gap-1.5">
            <span>{tr("Mỗi trang:", "Per page:")}</span>
            <select
              aria-label={tr("Số dòng mỗi trang", "Rows per page")}
              className="rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-2 py-1 text-xs text-[var(--ink)]"
              value={pageSize}
              onChange={(e) => {
                onPageSizeChange(Number(e.target.value));
                onPageChange(1);
              }}
            >
              {pageSizeOptions.map((opt) => (
                <option key={opt} value={opt}>
                  {opt}
                </option>
              ))}
            </select>
          </label>
        )}
        <div className="inline-flex items-center gap-1.5">
          <button
            type="button"
            className="rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--soft)] disabled:cursor-not-allowed disabled:opacity-45"
            disabled={safePage <= 1}
            onClick={() => onPageChange(safePage - 1)}
          >
            {tr("Trước", "Prev")}
          </button>
          <span className="px-1 font-medium text-[var(--ink)]">
            {safePage} / {totalPages}
          </span>
          <button
            type="button"
            className="rounded-md border border-[var(--field-border)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium text-[var(--ink)] hover:bg-[var(--soft)] disabled:cursor-not-allowed disabled:opacity-45"
            disabled={safePage >= totalPages}
            onClick={() => onPageChange(safePage + 1)}
          >
            {tr("Sau", "Next")}
          </button>
        </div>
      </div>
    </div>
  );
}

export function DataTable<T>({
  columns,
  rows,
  rowKey,
  empty,
  onRowClick,
  selectedKey,
  expandedKey,
  renderExpandedRow,
  pageSize = 10,
  pageSizeOptions,
  compact = false,
}: {
  columns: Column<T>[];
  rows: T[];
  rowKey: (row: T) => string;
  empty: ReactNode;
  onRowClick?: (row: T) => void;
  selectedKey?: string;
  expandedKey?: string | null;
  renderExpandedRow?: (row: T) => ReactNode;
  pageSize?: number;
  pageSizeOptions?: number[];
  compact?: boolean;
}) {
  const [page, setPage] = useState(1);
  const [currentPageSize, setCurrentPageSize] = useState(pageSize);

  if (!rows.length) return <EmptyState>{empty}</EmptyState>;

  const effectiveSize = pageSize <= 0 ? rows.length : currentPageSize;
  const totalPages = Math.max(1, Math.ceil(rows.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const visibleRows =
    pageSize <= 0 ? rows : rows.slice((safePage - 1) * effectiveSize, safePage * effectiveSize);

  return (
    <div>
      <div className={compact ? undefined : "overflow-x-auto"}>
        <table
          role={compact ? "table" : undefined}
          className={compact ? "w-full table-fixed text-left text-[13px]" : "min-w-full whitespace-nowrap text-left text-[13px]"}
        >
          <thead role={compact ? "rowgroup" : undefined}>
            <tr role={compact ? "row" : undefined} className="border-b border-[var(--line)] bg-[var(--surface-subtle)] text-[11px] uppercase tracking-wider text-[var(--muted)]">
              {columns.map((c) => (
                <th
                  key={c.header}
                  scope="col"
                  role={compact ? "columnheader" : undefined}
                  className={`${compact ? "px-3" : "px-3 first:pl-4 last:pr-4"} py-2.5 font-semibold ${c.className ?? ""}`}
                >
                  {c.header}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role={compact ? "rowgroup" : undefined}>
            {visibleRows.map((row) => {
              const key = rowKey(row);
              const isExpanded = Boolean(renderExpandedRow && expandedKey === key);
              const expandedContent = isExpanded ? renderExpandedRow?.(row) : null;
              return (
                <Fragment key={key}>
                  <tr
                    role={compact ? "row" : undefined}
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                    className={`border-b border-[var(--line)] last:border-0 transition-colors ${onRowClick ? "cursor-pointer hover:bg-[var(--soft)]" : ""} ${
                      isExpanded || selectedKey === key ? "bg-[var(--brand-soft)]" : ""
                    }`}
                  >
                    {columns.map((c) => (
                      <td
                        key={c.header}
                        role={compact ? "cell" : undefined}
                        className={`${compact ? "min-w-0 break-words px-3 py-2.5 align-top" : "px-3 py-3 first:pl-4 last:pr-4"} ${c.className ?? ""}`}
                      >
                        {c.cell(row)}
                      </td>
                    ))}
                  </tr>
                  {expandedContent && (
                    <tr role={compact ? "row" : undefined} className="border-b border-[var(--line)] bg-[var(--canvas)]">
                      <td
                        role={compact ? "cell" : undefined}
                        colSpan={columns.length}
                        className={`whitespace-normal border-l-2 border-l-[var(--brand)] ${compact ? "px-2 py-2 sm:px-3 sm:py-3" : "px-4 py-4"}`}
                      >
                        {expandedContent}
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      </div>
      {pageSize > 0 && (
        <PaginationBar
          page={safePage}
          pageSize={effectiveSize}
          total={rows.length}
          onPageChange={setPage}
          onPageSizeChange={setCurrentPageSize}
          pageSizeOptions={pageSizeOptions}
        />
      )}
    </div>
  );
}

const MODAL_SIZE = {
  md: "max-w-lg",
  lg: "max-w-2xl",
  xl: "max-w-4xl",
} as const;

export function Modal({
  title,
  subtitle,
  size = "md",
  children,
  onClose,
}: {
  title: string;
  subtitle?: string;
  size?: keyof typeof MODAL_SIZE;
  children: ReactNode;
  onClose?: () => void;
}) {
  useEffect(() => {
    if (!onClose) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose?.();
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-label={title}
        className={`flex max-h-[90dvh] w-full ${MODAL_SIZE[size]} flex-col overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-md)]`}
      >
        <div className="flex items-start justify-between gap-3 border-b border-[var(--line)] px-5 py-4">
          <div className="min-w-0">
            <h2 className="text-base font-semibold tracking-tight">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-[var(--muted)]">{subtitle}</p>}
          </div>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="grid size-8 shrink-0 cursor-pointer place-items-center rounded-lg text-[var(--muted)] hover:bg-[var(--soft)] hover:text-[var(--ink)]"
            >
              <Icon name="close" className="h-4 w-4" />
            </button>
          )}
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>
  );
}

const DRAWER_WIDTH = {
  md: "max-w-xl",
  lg: "max-w-2xl",
  xl: "max-w-3xl",
} as const;

/** Slide-over Sheet bên phải (giống LogDetailsDrawer của LiteLLM), hỗ trợ Escape và click nền để đóng. */
export function SlideOverDrawer({
  title,
  subtitle,
  headerBadge,
  headerActions,
  size = "lg",
  onClose,
  children,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  headerBadge?: ReactNode;
  headerActions?: ReactNode;
  size?: keyof typeof DRAWER_WIDTH;
  onClose: () => void;
  children: ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div
      className="fixed inset-0 z-40 flex justify-end bg-black/30 backdrop-blur-[1px]"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={typeof title === "string" ? title : "Details"}
        className={`flex h-full w-full ${DRAWER_WIDTH[size]} flex-col border-l border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-md)]`}
      >
        <header className="flex shrink-0 items-start justify-between gap-3 border-b border-[var(--line)] px-5 py-3.5">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              {headerBadge}
              <h2 className="truncate text-sm font-semibold text-[var(--ink)]">{title}</h2>
            </div>
            {subtitle && <div className="mt-0.5 truncate text-xs text-[var(--muted)]">{subtitle}</div>}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {headerActions}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close"
              className="grid size-8 cursor-pointer place-items-center rounded-lg border border-[var(--line)] bg-[var(--surface)] text-[var(--muted)] hover:bg-[var(--soft)] hover:text-[var(--ink)]"
            >
              <Icon name="close" className="h-4 w-4" />
            </button>
          </div>
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto p-5">{children}</div>
      </aside>
    </div>
  );
}

/** Sparkline SVG gọn nhẹ dùng trong KPI strip theo pattern UsageStatStrip của LiteLLM. */
export function Sparkline({
  values,
  color = "var(--brand)",
  className = "h-9 w-full",
}: {
  values: readonly number[];
  color?: string;
  className?: string;
}) {
  const gradId = useId().replace(/:/g, "");
  if (values.length < 2) return <div className={className} aria-hidden="true" />;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = max - min || 1;
  const w = 160;
  const h = 36;
  const pad = 4;
  const pts = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w;
    const y = h - pad - ((v - min) / span) * (h - pad * 2);
    return `${x.toFixed(1)} ${y.toFixed(1)}`;
  });
  const linePath = `M${pts.join(" L")}`;
  const areaPath = `${linePath} L${w} ${h} L0 ${h} Z`;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true" className={className}>
      <defs>
        <linearGradient id={`spark-${gradId}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={color} stopOpacity="0.22" />
          <stop offset="100%" stopColor={color} stopOpacity="0" />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#spark-${gradId})`} />
      <path d={linePath} fill="none" stroke={color} strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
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
          {tr("Hủy", "Cancel")}
        </button>
        <button className={btnDanger} onClick={onConfirm} disabled={busy}>
          {busy ? "..." : confirmLabel}
        </button>
      </div>
    </Modal>
  );
}
