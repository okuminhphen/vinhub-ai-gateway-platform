"use client";

import type { ReactNode } from "react";
import { useSessionUser } from "@/components/AppShell";
import { Card, PageHeader } from "@/components/ui";
import { tr } from "@/lib/i18n";

export function PoliciesAccess({ children }: { children: ReactNode }) {
  return useSessionUser()?.role === "platform_admin" ? children : (
    <p role="alert">{tr("Trang Policy dành cho Platform Admin.", "Policy pages are for Platform Admins.")}</p>
  );
}

export function PoliciesHeader({ tab, actions }: { tab: "routing" | "guardrail"; actions?: ReactNode }) {
  const isRouting = tab === "routing";
  return (
    <header className="space-y-4">
      <PageHeader
        title={isRouting ? "Routing Policy" : "Guardrail Policy"}
        subtitle={
          isRouting
            ? tr(
                "Quản lý định tuyến Router IRT (ngưỡng chất lượng τ) và danh sách model cho các ứng dụng.",
                "Manage Router IRT routing (quality threshold τ) and model pools across applications.",
              )
            : tr(
                "Quản lý quy tắc bảo vệ PII, prompt injection và egress cho các ứng dụng.",
                "Manage PII, prompt injection, and model egress protection rules across applications.",
              )
        }
      >
        {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
      </PageHeader>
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
