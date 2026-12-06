"use client";

import { useSessionUser } from "@/components/AppShell";
import { useThemePreference } from "@/components/ThemeToggle";
import { btn, Card, PageHeader } from "@/components/ui";
import { setLanguage, useLanguage } from "@/lib/i18n";

function Choices({ label, value, options, onChange }: {
  label: string;
  value: string;
  options: { value: string; label: string }[];
  onChange: (value: string) => void;
}) {
  return (
    <div role="group" aria-label={label} className="mt-3 flex flex-wrap gap-2">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          onClick={() => onChange(o.value)}
          className={`${btn} border ${o.value === value ? "border-[var(--accent)] bg-[var(--accent)] text-[var(--on-accent)]" : "border-[var(--field-border)] bg-[var(--surface)] text-[var(--ink)] hover:bg-[var(--soft)]"}`}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export default function Page() {
  const user = useSessionUser();
  const [theme, setTheme] = useThemePreference();
  const { language, t } = useLanguage();

  return (
    <div className="mx-auto max-w-4xl space-y-5">
      <PageHeader title={t.settings} subtitle={language === "en" ? "Customise appearance and language, and view your account." : "Tùy chỉnh giao diện, ngôn ngữ và xem thông tin tài khoản."} />
      <div className="grid gap-4 md:grid-cols-2">
      <Card>
        <h2 className="font-semibold">{t.appearance}</h2>
        <p className="text-sm text-[var(--muted)]">{t.appearanceHint}</p>
        <Choices label={t.appearance} value={theme} onChange={setTheme} options={[
          { value: "system", label: t.themeSystem },
          { value: "light", label: t.themeLight },
          { value: "dark", label: t.themeDark },
        ]} />
      </Card>
      <Card>
        <h2 className="font-semibold">{t.language}</h2>
        <p className="text-sm text-[var(--muted)]">{t.languageHint}</p>
        <Choices label={t.language} value={language} onChange={(v) => setLanguage(v === "en" ? "en" : "vi")} options={[
          { value: "vi", label: "Tiếng Việt" },
          { value: "en", label: "English" },
        ]} />
      </Card>
      </div>
      {user && (
        <Card className="flex flex-wrap items-center gap-4">
          <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center rounded-full bg-[var(--brand)] text-lg font-semibold uppercase text-white">{user.email[0]}</span>
          <div className="min-w-0 flex-1">
            <h2 className="font-semibold">{t.account}</h2>
            <p className="truncate text-sm">{user.email}</p>
          </div>
          <span className="rounded-full bg-[var(--soft)] px-3 py-1 text-xs font-medium">{user.role === "platform_admin" ? "Platform Admin" : "AI Engineer"}</span>
        </Card>
      )}
    </div>
  );
}
