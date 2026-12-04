"use client";

import { useSessionUser } from "@/components/AppShell";
import { useThemePreference } from "@/components/ThemeToggle";
import { btn, Card } from "@/components/ui";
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
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-2xl font-semibold tracking-tight">{t.settings}</h1>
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
      {user && (
        <Card>
          <h2 className="font-semibold">{t.account}</h2>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-6 gap-y-2 text-sm">
            <dt className="text-[var(--muted)]">{t.email}</dt>
            <dd className="[overflow-wrap:anywhere]">{user.email}</dd>
            <dt className="text-[var(--muted)]">{t.role}</dt>
            <dd>{user.role === "platform_admin" ? "Platform Admin" : "AI Engineer"}</dd>
          </dl>
        </Card>
      )}
    </div>
  );
}
