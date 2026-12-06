"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { useSessionUser } from "@/components/AppShell";
import { Card, PageHeader } from "@/components/ui";
import { tr } from "@/lib/i18n";

export function PoliciesAccess({ children }: { children: ReactNode }) {
  return useSessionUser()?.role === "platform_admin" ? children : (
    <p role="alert">{tr("Trang Policies dành cho Platform Admin.", "The Policies page is for Platform Admins.")}</p>
  );
}

export function PoliciesHeader({ tab, actions }: { tab: "routing" | "guardrail"; actions?: ReactNode }) {
  const tabs = [
    { id: "routing", label: "Routing Policies", href: "/policies" },
    { id: "guardrail", label: "Guardrail Policies", href: "/policies?tab=guardrail" },
  ];
  return (
    <header className="space-y-4">
      <PageHeader title="Policies" subtitle={tr(
        "Quản lý định tuyến và quy tắc bảo vệ cho các ứng dụng.",
        "Manage routing and protection rules across applications.",
      )}>
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </PageHeader>
      <nav aria-label={tr("Loại policy", "Policy type")} className="flex flex-wrap gap-4 border-b border-[var(--line)]">
        {tabs.map(({ id, label, href }) => (
          <Link key={id} href={href} aria-current={id === tab ? "page" : undefined}
            className={`border-b-2 px-1 pb-2 text-sm ${id === tab
              ? "border-[var(--brand)] font-semibold text-[var(--ink)]"
              : "border-transparent text-[var(--muted)] hover:text-[var(--ink)]"}`}>
            {label}
          </Link>
        ))}
      </nav>
    </header>
  );
}

export function PolicyLibraryCard({ name, version, status, summary, apps, actions }: {
  name: string;
  version: string;
  status: ReactNode;
  summary?: ReactNode;
  apps: { id: string; name: string; version: string; action?: ReactNode }[];
  actions: ReactNode;
}) {
  const count = tr(`${apps.length} app đang áp dụng`, `${apps.length} ${apps.length === 1 ? "app" : "apps"} attached`);
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h2 className="max-w-full break-words font-semibold">{name}</h2>
        {status}
      </div>
      {summary && <div className="text-sm text-[var(--muted)]">{summary}</div>}
      <div className="flex flex-wrap items-start justify-between gap-3 text-sm text-[var(--muted)]">
        {apps.length ? (
          <details>
            <summary className="cursor-pointer hover:text-[var(--ink)]">{count}</summary>
            <ul className="mt-2 space-y-1 pl-4">
              {apps.map((app) => (
                <li key={app.id} className="flex flex-wrap items-center gap-2">
                  <span>{app.name} · <code>{app.version}</code></span>
                  {app.action}
                </li>
              ))}
            </ul>
          </details>
        ) : <span>{count}</span>}
        <code>{version}</code>
      </div>
      <div className="flex flex-wrap gap-2">{actions}</div>
    </Card>
  );
}
