"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { f02Api, getToken, setToken } from "@/lib/f02Api";
import type { User } from "@/lib/f02Api";
import { btnGhost } from "@/components/ui";
import { DisplayNamesProvider } from "@/components/DisplayNames";
import { ThemeToggle } from "@/components/ThemeToggle";
import { g1DemoEnabled } from "@/lib/g1-demo";

const SessionContext = createContext<User | null>(null);
export const useSessionUser = () => useContext(SessionContext);

// Các mục Dashboard đã nối vào phiên đăng nhập chung.
const NAV = [
  { href: "/overview", label: "Overview", icon: "◷" },
  { href: "/applications", label: "Applications & Keys", icon: "▦" },
  { href: "/playground", label: "Playground", icon: "⌘" },
  { href: "/requests", label: "Request Traces", icon: "≡" },
];

const MODELS_NAV = { href: "/models", label: "Models", icon: "▤" };
const POLICIES_NAV = { href: "/policies", label: "Policies", icon: "⚙" };
const EVALUATION_NAV = { href: "/evaluations", label: "Evaluation", icon: "◉" };

const ROLE_LABEL = { ai_engineer: "AI Engineer", platform_admin: "Platform Admin" } as const;

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);

  useEffect(() => {
    const login = "/login?next=" + encodeURIComponent(window.location.pathname + window.location.search);
    if (!getToken()) {
      router.replace(login);
      return;
    }
    let active = true;
    f02Api.me().then((session) => {
      if (active) setUser(session);
    }).catch(() => {
      if (!active) return;
      setToken(null);
      router.replace(login);
    });
    return () => { active = false; };
  }, [router]);

  if (!user) {
    return <div className="grid min-h-dvh place-items-center text-sm text-[var(--muted)]">Loading…</div>;
  }

  const nav = user.role === "platform_admin" ? [...NAV, MODELS_NAV, POLICIES_NAV, EVALUATION_NAV] : NAV;
  const current = nav.find((n) => pathname === n.href || pathname.startsWith(n.href + "/"));
  const currentLabel = pathname.includes("/evaluation-reports/") ? "Báo cáo của app" : current?.label;

  return (
    <SessionContext.Provider value={user}>
      <div className="min-h-dvh md:grid md:grid-cols-[232px_1fr]">
        <aside
          id="dashboard-menu"
          className={`${menuOpen ? "block" : "hidden"} border-b border-[var(--line)] bg-[var(--surface)] p-4 md:block md:border-b-0 md:border-r`}
        >
          <div className="mb-6 text-lg font-semibold text-[var(--accent)]">◈ SmartRoute</div>
          <p className="mb-4 [overflow-wrap:anywhere] text-sm text-[var(--muted)] md:hidden">{user.email}</p>
          <nav aria-label="Main" className="space-y-1">
            {nav.map((n) => {
              const active = n === current;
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
          <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-[var(--line)] bg-[var(--surface)] px-4 py-3">
            <div className="flex items-center gap-3">
              <button className={`${btnGhost} md:hidden`} aria-expanded={menuOpen} aria-controls="dashboard-menu" onClick={() => setMenuOpen((v) => !v)}>
                Menu
              </button>
              <span className="text-sm text-[var(--muted)]">Dashboard / {currentLabel ?? ""}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <ThemeToggle />
              <span className="hidden md:inline">{user.email}</span>
              <span className="whitespace-nowrap rounded-full bg-[var(--soft)] px-2 py-0.5 text-xs">{ROLE_LABEL[user.role]}</span>
              <button
                className={`${btnGhost} whitespace-nowrap`}
                disabled={signingOut}
                onClick={async () => {
                  setSigningOut(true);
                  await f02Api.logout();
                  setUser(null);
                  router.replace("/login");
                }}
              >
                {signingOut ? "Đang đăng xuất…" : "Đăng xuất"}
              </button>
            </div>
          </header>
          <main className="min-w-0 flex-1 p-4 md:p-6">
            {g1DemoEnabled && <p className="mb-4 text-sm text-[var(--muted)]">Dữ liệu demo tổng hợp</p>}
            <DisplayNamesProvider key={user.id + "/" + user.role} role={user.role}>
              {children}
            </DisplayNamesProvider>
          </main>
        </div>
      </div>
    </SessionContext.Provider>
  );
}
