"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { f02Api, getToken } from "@/lib/f02Api";
import type { User } from "@/lib/f02Api";
import { btnGhost } from "@/components/ui";

const SessionContext = createContext<User | null>(null);
export const useSessionUser = () => useContext(SessionContext);

// Menu theo wireframe G1. Chỉ F02 (Applications, Playground); các màn khác do feature khác làm.
const NAV = [
  { href: "/applications", label: "Applications & Keys", icon: "▦" },
  { href: "/playground", label: "Playground", icon: "⌘" },
];

const ROLE_LABEL = { ai_engineer: "AI Engineer", platform_admin: "Platform Admin" } as const;

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    if (!getToken()) {
      router.replace("/login");
      return;
    }
    f02Api
      .me()
      .then(setUser)
      .catch(() => {
        f02Api.logout();
        router.replace("/login");
      });
  }, [router]);

  if (!user) {
    return <div className="grid min-h-dvh place-items-center text-sm text-[var(--muted)]">Loading…</div>;
  }

  const current = NAV.find((n) => pathname.startsWith(n.href));

  return (
    <SessionContext.Provider value={user}>
      <div className="min-h-dvh md:grid md:grid-cols-[232px_1fr]">
        <aside
          className={`${menuOpen ? "block" : "hidden"} border-b border-[var(--line)] bg-[var(--surface)] p-4 md:block md:border-b-0 md:border-r`}
        >
          <div className="mb-6 text-lg font-semibold text-[var(--accent)]">◈ SmartRoute</div>
          <nav aria-label="Main" className="space-y-1">
            {NAV.map((n) => {
              const active = pathname.startsWith(n.href);
              return (
                <Link
                  key={n.href}
                  href={n.href}
                  onClick={() => setMenuOpen(false)}
                  aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-2 rounded-md px-3 py-2 text-sm ${active ? "bg-[var(--soft)] font-medium text-[var(--accent)]" : "text-[var(--ink)] hover:bg-[var(--soft)]"}`}
                >
                  <span aria-hidden="true">{n.icon}</span>
                  {n.label}
                </Link>
              );
            })}
          </nav>
        </aside>
        <div className="flex min-w-0 flex-col">
          <header className="flex items-center justify-between gap-3 border-b border-[var(--line)] bg-[var(--surface)] px-4 py-3">
            <div className="flex items-center gap-3">
              <button className={`${btnGhost} md:hidden`} aria-expanded={menuOpen} onClick={() => setMenuOpen((v) => !v)}>
                Menu
              </button>
              <span className="text-sm text-[var(--muted)]">Dashboard / {current?.label ?? ""}</span>
            </div>
            <div className="flex items-center gap-3 text-sm">
              <span className="hidden sm:inline">{user.email}</span>
              <span className="rounded-full bg-[var(--soft)] px-2 py-0.5 text-xs">{ROLE_LABEL[user.role]}</span>
              <button
                className={btnGhost}
                onClick={() => {
                  f02Api.logout();
                  router.replace("/login");
                }}
              >
                Logout
              </button>
            </div>
          </header>
          <main className="min-w-0 flex-1 p-4 md:p-6">{children}</main>
        </div>
      </div>
    </SessionContext.Provider>
  );
}
