"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { APP_NAME } from "@/lib/brand";
import { f02Api, getToken, setToken } from "@/lib/f02Api";
import type { User } from "@/lib/f02Api";
import { Modal, btnGhost } from "@/components/ui";
import { DisplayNamesProvider } from "@/components/DisplayNames";
import { useThemePreference } from "@/components/ThemeToggle";
import { BrandMark, Icon, Logo } from "@/components/icons";
import { setLanguage, tr, useLanguage } from "@/lib/i18n";
import { g1DemoEnabled } from "@/lib/g1-demo";
import { GuidedTour } from "@/components/GuidedTour";
import { readFlag, writeFlag } from "@/lib/onboarding";

const SessionContext = createContext<User | null>(null);
export const useSessionUser = () => useContext(SessionContext);

// Các mục Dashboard theo phạm vi F01–F05, sắp xếp theo nhóm Observe & Gateway giống LiteLLM.
const NAV_GROUPS = [
  {
    title: "groupObserve" as const,
    items: [
      { href: "/overview", get label() { return tr("Tổng quan", "Overview"); }, icon: "overview" as const, adminOnly: false },
      { href: "/requests", get label() { return tr("Lịch sử yêu cầu", "Request Traces"); }, icon: "requests" as const, adminOnly: false },
      ...(process.env.NEXT_PUBLIC_HIDE_POLICY_TOOLS === "true" ? [] : [
        { href: "/trace-simulation", get label() { return tr("Mô phỏng yêu cầu", "Trace Simulation"); }, icon: "simulation" as const, adminOnly: false },
      ]),
    ],
  },
  {
    title: "groupGateway" as const,
    items: [
      { href: "/applications", get label() { return tr("Ứng dụng và khóa", "Applications & Keys"); }, icon: "apps" as const, adminOnly: false },
      { href: "/playground", get label() { return tr("Thử nghiệm", "Playground"); }, icon: "playground" as const, adminOnly: false },
      { href: "/models", get label() { return tr("Model và nhà cung cấp", "Models & Providers"); }, icon: "models" as const, adminOnly: true },
      { href: "/routing-policy", get label() { return tr("Chính sách định tuyến", "Routing Policy"); }, icon: "policies" as const, adminOnly: true },
      { href: "/guardrail-policy", get label() { return tr("Chính sách bảo vệ", "Guardrail Policy"); }, icon: "shield" as const, adminOnly: true },
    ],
  },
];
const SETTINGS_HREF = "/settings";

const ROLE_LABEL = { get ai_engineer() { return tr("Kỹ sư AI", "AI Engineer"); }, get platform_admin() { return tr("Quản trị viên", "Platform Admin"); } } as const;
const THEME_CYCLE = { system: "light", light: "dark", dark: "system" } as const;

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [accountOpen, setAccountOpen] = useState(false);
  const [jumpOpen, setJumpOpen] = useState(false);
  const [jumpQuery, setJumpQuery] = useState("");
  // undefined: chưa tự quyết (mở nếu tài khoản chưa xem); null: đã đóng.
  const [tourChoice, setTourStep] = useState<number | null>();
  const { language, t } = useLanguage();
  const [theme, selectTheme] = useThemePreference();

  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  useEffect(() => {
    if (user && pathname.startsWith("/requests")) writeFlag(user.id, "tracesVisited");
  }, [user, pathname]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setJumpOpen((open) => !open);
        setJumpQuery("");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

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

  const groups = useMemo(
    () =>
      NAV_GROUPS.map((g) => ({
        ...g,
        items: g.items.filter((n) => !n.adminOnly || user?.role === "platform_admin"),
      })),
    [user?.role],
  );
  const nav = useMemo(() => groups.flatMap((g) => g.items), [groups]);

  if (!user) {
    return <div className="grid min-h-dvh place-items-center text-sm text-[var(--muted)]">{language === "vi" ? "Đang tải…" : "Loading…"}</div>;
  }

  const tourStep = tourChoice === undefined ? (readFlag(user.id, "tourSeen") ? null : 0) : tourChoice;
  const closeTour = () => {
    writeFlag(user.id, "tourSeen");
    setTourStep(null);
  };
  const current = nav.find((n) => pathname === n.href || pathname.startsWith(n.href + "/"));
  const settingsActive = pathname === SETTINGS_HREF;
  const currentLabel = pathname.includes("/evaluation-reports/") ? t.appReport : settingsActive ? t.settings : current?.label;

  const jumpItems = [
    ...nav.map((n) => ({ href: n.href, label: n.label, icon: n.icon })),
    { href: SETTINGS_HREF, label: t.settings, icon: "settings" as const },
  ].filter((item) => item.label.toLowerCase().includes(jumpQuery.trim().toLowerCase()));

  const themeIcon = theme === "dark" ? "moon" : theme === "light" ? "sun" : "monitor";
  const themeLabel = theme === "dark" ? t.themeDark : theme === "light" ? t.themeLight : t.themeSystem;

  return (
    <SessionContext.Provider value={user}>
      <div className={`min-h-dvh md:grid ${collapsed ? "md:grid-cols-[72px_1fr]" : "md:grid-cols-[244px_1fr]"} transition-[grid-template-columns] duration-150`}>
        <aside
          id="dashboard-menu"
          className={`${menuOpen ? "block" : "hidden"} border-b border-[var(--line)] bg-[var(--surface)] px-3 py-3.5 md:sticky md:top-0 md:flex md:h-dvh md:flex-col md:overflow-y-auto md:border-b-0 md:border-r`}
        >
          <div className={`mb-5 flex items-center ${collapsed ? "justify-center" : "justify-between px-1.5"}`}>
            <Link href="/" className="flex items-center gap-2 text-base" title={`${APP_NAME} AI Gateway`}>
              {collapsed ? <BrandMark /> : <Logo />}
            </Link>
            {!collapsed && (
              <span className="rounded-full bg-[var(--neutral-bg)] px-2 py-0.5 text-[10px] font-semibold text-[var(--muted)]">
                G1
              </span>
            )}
          </div>

          <nav aria-label="Main" className="space-y-5">
            {groups.map((g) => (
              <div key={g.title} role="group" aria-label={t[g.title]} className="space-y-0.5">
                {!collapsed && (
                  <p aria-hidden="true" className="mb-1.5 px-2.5 text-[10.5px] font-semibold uppercase tracking-wider text-[var(--muted)]">
                    {t[g.title]}
                  </p>
                )}
                {g.items.map((n) => {
                  const active = n === current;
                  return (
                    <Link
                      key={n.href}
                      href={n.href}
                      data-tour-target={n.href}
                      title={collapsed ? n.label : undefined}
                      onClick={() => setMenuOpen(false)}
                      aria-current={active ? "page" : undefined}
                      className={`relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] transition-colors ${collapsed ? "justify-center px-0" : ""} ${
                        active
                          ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)] before:absolute before:inset-y-1.5 before:left-0 before:w-[3px] before:rounded-r-full before:bg-[var(--brand)]"
                          : "font-medium text-[var(--muted)] hover:bg-[var(--soft)] hover:text-[var(--ink)]"
                      }`}
                    >
                      <Icon name={n.icon} className="h-[17px] w-[17px] shrink-0" />
                      {!collapsed && <span className="truncate">{n.label}</span>}
                    </Link>
                  );
                })}
              </div>
            ))}
          </nav>

          <div className="mt-6 space-y-1 border-t border-[var(--line)] pt-3 md:mt-auto">
            <Link
              href={SETTINGS_HREF}
              title={collapsed ? t.settings : undefined}
              onClick={() => setMenuOpen(false)}
              aria-current={settingsActive ? "page" : undefined}
              className={`relative flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] transition-colors ${collapsed ? "justify-center px-0" : ""} ${
                settingsActive
                  ? "bg-[var(--brand-soft)] font-semibold text-[var(--brand)] before:absolute before:inset-y-1.5 before:left-0 before:w-[3px] before:rounded-r-full before:bg-[var(--brand)]"
                  : "font-medium text-[var(--muted)] hover:bg-[var(--soft)] hover:text-[var(--ink)]"
              }`}
            >
              <Icon name="settings" className="h-[17px] w-[17px] shrink-0" />
              {!collapsed && <span>{t.settings}</span>}
            </Link>
            <Link
              href="/privacy"
              title={collapsed ? tr("Chính sách dữ liệu", "Privacy policy") : undefined}
              onClick={() => setMenuOpen(false)}
              className={`flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13px] font-medium text-[var(--muted)] transition-colors hover:bg-[var(--soft)] hover:text-[var(--ink)] ${collapsed ? "justify-center px-0" : ""}`}
            >
              <Icon name="shield" className="h-[17px] w-[17px] shrink-0" />
              {!collapsed && <span>{tr("Chính sách dữ liệu", "Data & Privacy")}</span>}
            </Link>
            <button
              type="button"
              title={collapsed ? t.showGuide : undefined}
              className={`flex h-9 w-full cursor-pointer items-center gap-2.5 rounded-lg px-2.5 text-left text-[13px] font-medium text-[var(--muted)] transition-colors hover:bg-[var(--soft)] hover:text-[var(--ink)] ${collapsed ? "justify-center px-0" : ""}`}
              onClick={() => {
                setMenuOpen(false);
                setTourStep(0);
              }}
            >
              <Icon name="help" className="h-[17px] w-[17px] shrink-0" />
              {!collapsed && <span>{t.showGuide}</span>}
            </button>
          </div>

          {/* Tài khoản ở cuối sidebar; bấm vào mới hiện lựa chọn đăng xuất. */}
          <div className="relative mt-3 border-t border-[var(--line)] pt-3"
            onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setAccountOpen(false); }}
            onKeyDown={(event) => { if (event.key === "Escape") setAccountOpen(false); }}>
            {accountOpen && (
              <div id="account-menu" role="menu" aria-label={t.account}
                className="absolute bottom-full left-0 right-0 z-30 mb-2 min-w-48 overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] p-1.5 shadow-[var(--shadow-md)]">
                <p className="truncate px-3 py-2 text-xs text-[var(--muted)]" title={user.email}>{user.email}</p>
                <button
                  type="button"
                  role="menuitem"
                  className="flex w-full cursor-pointer items-center rounded-lg px-3 py-2 text-left text-sm text-[var(--error)] hover:bg-[var(--error-bg)] disabled:opacity-60"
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
              className={`flex w-full cursor-pointer items-center gap-2.5 rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-2 text-left transition-colors hover:bg-[var(--soft)] ${collapsed ? "justify-center p-1.5" : ""}`}>
              <span aria-hidden="true" className="grid size-8 shrink-0 place-items-center rounded-full bg-[var(--brand)] text-xs font-bold uppercase text-white">{user.email[0]}</span>
              {!collapsed && (
                <>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-xs font-semibold">{user.email}</span>
                    <span className="block text-[11px] text-[var(--muted)]">{ROLE_LABEL[user.role]}</span>
                  </span>
                  <span aria-hidden="true" className="text-[var(--muted)]">⋯</span>
                </>
              )}
            </button>
          </div>
        </aside>

        <div className="flex min-w-0 flex-col">
          {/* LiteLLM-style DashboardHeader */}
          <header className="sticky top-0 z-20 flex min-h-12 items-center justify-between gap-3 py-2 border-b border-[var(--line)] bg-[var(--surface)] px-4 md:px-6">
            <div className="flex min-w-0 items-center gap-2.5">
              <button
                type="button"
                data-tour-menu
                className={`${btnGhost} md:hidden`}
                aria-expanded={menuOpen}
                aria-controls="dashboard-menu"
                onClick={() => setMenuOpen((v) => !v)}
              >
                Menu
              </button>
              <button
                type="button"
                aria-label={collapsed ? tr("Mở rộng thanh bên", "Expand sidebar") : tr("Thu gọn thanh bên", "Collapse sidebar")}
                title={collapsed ? tr("Mở rộng thanh bên", "Expand sidebar") : tr("Thu gọn thanh bên", "Collapse sidebar")}
                onClick={() => setCollapsed((v) => !v)}
                className="hidden h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-[var(--line)] bg-[var(--surface)] text-[var(--muted)] transition-colors hover:bg-[var(--soft)] hover:text-[var(--ink)] md:inline-flex"
              >
                <Icon name="panelLeft" className="h-4 w-4" />
              </button>
              <span className="min-w-0 truncate text-sm text-[var(--muted)]">
                <span className="hidden sm:inline">{tr("Bảng điều khiển", "Dashboard")} <span aria-hidden="true" className="mx-1">/</span></span>
                <span className="font-semibold text-[var(--ink)]">{currentLabel ?? ""}</span>
              </span>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => { setJumpQuery(""); setJumpOpen(true); }}
                className="hidden h-8 w-52 cursor-pointer items-center gap-2 rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] px-2.5 text-xs text-[var(--muted)] transition-colors hover:border-[var(--field-border)] sm:inline-flex"
              >
                <Icon name="search" className="h-3.5 w-3.5 shrink-0" />
                <span className="flex-1 truncate text-left">{tr("Chuyển nhanh trang…", "Jump to page…")}</span>
                <kbd className="rounded border border-[var(--line)] bg-[var(--surface)] px-1.5 py-0.5 text-[10px]">Ctrl K</kbd>
              </button>

              <span className="hidden items-center gap-1.5 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 py-1 text-xs font-medium lg:inline-flex">
                <span className="h-2 w-2 rounded-full bg-[var(--success)]" aria-hidden="true" />
                {ROLE_LABEL[user.role]}
              </span>

              <button
                type="button"
                onClick={() => setLanguage(language === "vi" ? "en" : "vi")}
                aria-label={tr("Đổi ngôn ngữ", "Switch language")}
                title={tr("Đổi ngôn ngữ (VI / EN)", "Switch language (VI / EN)")}
                className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-semibold text-[var(--ink)] transition-colors hover:bg-[var(--soft)]"
              >
                <span className={language === "vi" ? "text-[var(--brand)]" : "text-[var(--muted)]"}>VI</span>
                <span className="text-[var(--muted)]">/</span>
                <span className={language === "en" ? "text-[var(--brand)]" : "text-[var(--muted)]"}>EN</span>
              </button>

              <button
                type="button"
                onClick={() => selectTheme(THEME_CYCLE[theme])}
                aria-label={`${t.appearance}: ${themeLabel}`}
                title={`${t.appearance}: ${themeLabel}`}
                className="inline-flex h-8 w-8 cursor-pointer items-center justify-center rounded-lg border border-[var(--line)] bg-[var(--surface)] text-[var(--muted)] transition-colors hover:bg-[var(--soft)] hover:text-[var(--ink)]"
              >
                <Icon name={themeIcon} className="h-4 w-4" />
              </button>
            </div>
          </header>
          <main className="mx-auto w-full min-w-0 max-w-[1440px] flex-1 p-4 md:px-6 md:py-5">
            {tourStep !== null && <GuidedTour step={tourStep} menuOpen={menuOpen} onStep={setTourStep} onClose={closeTour} />}
            {g1DemoEnabled && <p className="mb-3 text-xs text-[var(--muted)]">{tr("Dữ liệu demo tổng hợp", "Synthetic demo data")}</p>}
            <DisplayNamesProvider key={user.id + "/" + user.role + "/" + language} role={user.role}>
              {children}
            </DisplayNamesProvider>
          </main>
        </div>
      </div>

      {jumpOpen && (
        <Modal
          title={tr("Chuyển nhanh", "Quick jump")}
          subtitle={tr("Chọn màn hình trong phạm vi quyền của bạn", "Jump to any screen in your role scope")}
          onClose={() => setJumpOpen(false)}
        >
          <div className="space-y-3">
            <input
              autoFocus
              type="search"
              value={jumpQuery}
              onChange={(e) => setJumpQuery(e.target.value)}
              placeholder={tr("Nhập tên trang…", "Type a page name…")}
              className="w-full rounded-lg border border-[var(--line)] bg-[var(--surface)] px-3 py-2 text-sm text-[var(--ink)] outline-none focus:border-[var(--brand)]"
            />
            <ul className="space-y-1">
              {jumpItems.map((item) => (
                <li key={item.href}>
                  <button
                    type="button"
                    onClick={() => {
                      setJumpOpen(false);
                      router.push(item.href);
                    }}
                    className="flex w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm hover:bg-[var(--soft)]"
                  >
                    <Icon name={item.icon} className="h-4 w-4 text-[var(--muted)]" />
                    <span className="flex-1 font-medium">{item.label}</span>
                    <span className="text-xs text-[var(--muted)]">{item.href}</span>
                  </button>
                </li>
              ))}
              {jumpItems.length === 0 && (
                <li className="px-3 py-4 text-center text-sm text-[var(--muted)]">
                  {tr("Không tìm thấy trang phù hợp.", "No matching page found.")}
                </li>
              )}
            </ul>
          </div>
        </Modal>
      )}
    </SessionContext.Provider>
  );
}
