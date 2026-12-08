"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useState } from "react";
import type { ReactNode } from "react";
import { f02Api, getToken, setToken } from "@/lib/f02Api";
import type { User } from "@/lib/f02Api";
import { btnGhost } from "@/components/ui";
import { DisplayNamesProvider } from "@/components/DisplayNames";
import { useThemePreference } from "@/components/ThemeToggle";
import { Icon, Logo } from "@/components/icons";
import { tr, useLanguage } from "@/lib/i18n";
import { g1DemoEnabled } from "@/lib/g1-demo";
import { GuidedTour, TOUR_STEPS } from "@/components/GuidedTour";
import { readFlag, writeFlag } from "@/lib/onboarding";

const SessionContext = createContext<User | null>(null);
export const useSessionUser = () => useContext(SessionContext);

// Các mục Dashboard đã nối vào phiên đăng nhập chung, chia nhóm theo công việc.
const NAV_GROUPS = [
  {
    title: "groupGateway" as const,
    items: [
      { href: "/applications", label: "Applications & Keys", icon: "apps" as const, adminOnly: false },
      { href: "/playground", label: "Playground", icon: "playground" as const, adminOnly: false },
      { href: "/models", label: "Models", icon: "models" as const, adminOnly: true },
      { href: "/routing-policy", label: "Routing Policy", icon: "policies" as const, adminOnly: true },
      { href: "/guardrail-policy", label: "Guardrail Policy", icon: "shield" as const, adminOnly: true },
    ],
  },
  {
    title: "groupObserve" as const,
    items: [
      { href: "/overview", label: "Overview", icon: "overview" as const, adminOnly: false },
      { href: "/requests", label: "Request Traces", icon: "requests" as const, adminOnly: false },
      { href: "/trace-simulation", label: "Trace Simulation", icon: "simulation" as const, adminOnly: false },
    ],
  },
];
const SETTINGS_HREF = "/settings";

const ROLE_LABEL = { ai_engineer: "AI Engineer", platform_admin: "Platform Admin" } as const;

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  // undefined: chưa tự quyết (mở nếu tài khoản chưa xem); null: đã đóng.
  const [tourChoice, setTourStep] = useState<number | null>();
  const { language, t } = useLanguage();
  useThemePreference();

  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  useEffect(() => {
    if (user && pathname.startsWith("/requests")) writeFlag(user.id, "tracesVisited");
  }, [user, pathname]);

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

  const groups = NAV_GROUPS.map((g) => ({ ...g, items: g.items.filter((n) => !n.adminOnly || user.role === "platform_admin") }));
  const nav = groups.flatMap((g) => g.items);
  const tourStep = tourChoice === undefined ? (readFlag(user.id, "tourSeen") ? null : 0) : tourChoice;
  const tourHref = tourStep === null ? null : TOUR_STEPS[tourStep].href;
  const closeTour = () => {
    writeFlag(user.id, "tourSeen");
    setTourStep(null);
  };
  const current = nav.find((n) => pathname === n.href || pathname.startsWith(n.href + "/"));
  const settingsActive = pathname === SETTINGS_HREF;
  const currentLabel = pathname.includes("/evaluation-reports/") ? t.appReport : settingsActive ? t.settings : current?.label;

  return (
    <SessionContext.Provider value={user}>
      <div className="min-h-dvh md:grid md:grid-cols-[236px_1fr]">
        <aside
          id="dashboard-menu"
          className={`${menuOpen ? "block" : "hidden"} border-b border-[var(--line)] bg-[var(--surface)] px-3 py-4 md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:overflow-y-auto md:border-b-0 md:border-r`}
        >
          <Link href="/" className="mb-5 block px-2 text-base"><Logo /></Link>
          <nav aria-label="Main" className="space-y-5">
            {groups.map((g) => (
              <div key={g.title} role="group" aria-label={t[g.title]} className="space-y-0.5">
                <p aria-hidden="true" className="mb-1 px-3 text-[11px] font-semibold uppercase tracking-wider text-[var(--muted)]">{t[g.title]}</p>
                {g.items.map((n) => {
                  const active = n === current;
                  return (
                    <Link
                      key={n.href}
                      href={n.href}
                      onClick={() => setMenuOpen(false)}
                      aria-current={active ? "page" : undefined}
                      className={`flex h-9 items-center gap-2.5 rounded-md px-3 text-sm ${active ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)]" : "text-[var(--ink)] hover:bg-[var(--soft)]"} ${n.href === tourHref ? "ring-2 ring-[var(--brand)]" : ""}`}
                    >
                      <Icon name={n.icon} />
                      {n.label}
                    </Link>
                  );
                })}
              </div>
            ))}
          </nav>
          <div className="mt-6 space-y-1 border-t border-[var(--line)] pt-3 md:mt-auto">
            <Link
              href={SETTINGS_HREF}
              onClick={() => setMenuOpen(false)}
              aria-current={settingsActive ? "page" : undefined}
              className={`flex h-9 items-center gap-2.5 rounded-md px-3 text-sm ${settingsActive ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)]" : "text-[var(--ink)] hover:bg-[var(--soft)]"}`}
            >
              <Icon name="settings" />
              {t.settings}
            </Link>
            <button
              type="button"
              className="flex h-9 w-full items-center gap-2.5 rounded-md px-3 text-left text-sm text-[var(--ink)] hover:bg-[var(--soft)]"
              onClick={() => {
                setMenuOpen(false);
                setTourStep(0);
              }}
            >
              <Icon name="help" />
              {t.showGuide}
            </button>
          </div>
          {/* Tài khoản ở cuối sidebar; bấm vào mới hiện lựa chọn đăng xuất. */}
          <div className="relative mt-3 border-t border-[var(--line)] pt-3"
            onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setAccountOpen(false); }}
            onKeyDown={(event) => { if (event.key === "Escape") setAccountOpen(false); }}>
            {accountOpen && (
              <div id="account-menu" role="menu" aria-label={t.account}
                className="absolute bottom-full left-0 right-0 mb-2 overflow-hidden rounded-lg border border-[var(--line)] bg-[var(--surface)] p-1 shadow-lg">
                <p className="truncate px-3 py-2 text-xs text-[var(--muted)]" title={user.email}>{user.email}</p>
                <button
                  type="button"
                  role="menuitem"
                  className="flex w-full items-center rounded-md px-3 py-2 text-left text-sm text-[var(--error)] hover:bg-[var(--error-bg)] disabled:opacity-60"
                  disabled={signingOut}
                  onClick={async () => {
                    setSigningOut(true);
                    await f02Api.logout();
                    queryClient.clear();
                    setUser(null);
                    router.replace("/login");
                  }}
                >
                  {signingOut ? t.signingOut : t.signOut}
                </button>
              </div>
            )}
            <button type="button" aria-haspopup="menu" aria-expanded={accountOpen} aria-controls="account-menu"
              onClick={() => setAccountOpen((v) => !v)}
              className="flex w-full items-center gap-2 rounded-lg p-1.5 text-left hover:bg-[var(--soft)]">
              <span aria-hidden="true" className="grid size-9 shrink-0 place-items-center rounded-full bg-[var(--brand)] font-semibold uppercase text-white">{user.email[0]}</span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">{user.email}</span>
                <span className="block text-xs text-[var(--muted)]">{ROLE_LABEL[user.role]}</span>
              </span>
              <span aria-hidden="true" className="text-[var(--muted)]">⋯</span>
            </button>
          </div>
        </aside>
        <div className="flex min-w-0 flex-col">
          <header className="flex h-12 items-center justify-between gap-3 border-b border-[var(--line)] bg-[var(--surface)] px-4 md:px-6">
            <div className="flex items-center gap-3">
              <button className={`${btnGhost} md:hidden`} aria-expanded={menuOpen} aria-controls="dashboard-menu" onClick={() => setMenuOpen((v) => !v)}>
                Menu
              </button>
              <span className="text-sm text-[var(--muted)]">Dashboard <span aria-hidden="true">/</span> <span className="font-medium text-[var(--ink)]">{currentLabel ?? ""}</span></span>
            </div>
          </header>
          <main className="mx-auto w-full min-w-0 max-w-[1400px] flex-1 p-4 md:px-8 md:py-6">
            {tourStep !== null && <GuidedTour step={tourStep} onStep={setTourStep} onClose={closeTour} />}
            {g1DemoEnabled && <p className="mb-4 text-sm text-[var(--muted)]">{tr("Dữ liệu demo tổng hợp", "Synthetic demo data")}</p>}
            <DisplayNamesProvider key={user.id + "/" + user.role + "/" + language} role={user.role}>
              {children}
            </DisplayNamesProvider>
          </main>
        </div>
      </div>
    </SessionContext.Provider>
  );
}
