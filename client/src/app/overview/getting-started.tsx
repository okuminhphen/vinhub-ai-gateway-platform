"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { useLanguage } from "@/lib/i18n";
import { readFlag, writeFlag } from "@/lib/onboarding";
import { getRequestHistory } from "@/lib/observability";

type Progress = { app: boolean; key: boolean; request: boolean };

async function loadProgress(token: string, signal: AbortSignal): Promise<Progress> {
  const [apps, history] = await Promise.all([f02Api.listApps(), getRequestHistory(token, { limit: 1 }, signal)]);
  // Giới hạn 10 ứng dụng đầu để không gọi quá nhiều lượt chỉ cho checklist.
  const keys = await Promise.all(apps.slice(0, 10).map((app) => f02Api.listKeys(app.id)));
  return {
    app: apps.length > 0,
    key: keys.some((list) => list.some((item) => !item.revoked_at)),
    request: history.items.length > 0,
  };
}

const STEPS = [
  { id: "app", title: "createApp", body: "createAppBody", href: "/applications", action: "createAppAction" },
  { id: "key", title: "getKey", body: "getKeyBody", href: "/applications", action: "getKeyAction" },
  { id: "request", title: "tryPlayground", body: "tryPlaygroundBody", href: "/playground", action: "tryPlaygroundAction" },
  { id: "trace", title: "firstTrace", body: "firstTraceBody", href: "/requests", action: "firstTraceAction" },
] as const;

export function GettingStarted({ userId, token }: { userId: string; token: string }) {
  const [hidden, setHidden] = useState(() => readFlag(userId, "checklistHidden"));
  const [progress, setProgress] = useState<Progress>();
  const { t } = useLanguage();

  useEffect(() => {
    if (hidden) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    loadProgress(token, signal)
      .then((value) => { if (!controller.signal.aborted) setProgress(value); })
      .catch(() => { /* Không đọc được tiến độ thì không hiện checklist, tránh báo sai. */ });
    return () => controller.abort();
  }, [hidden, token]);

  if (hidden) {
    return (
      <button type="button" className={`${btnGhost} w-fit justify-self-start`} onClick={() => { writeFlag(userId, "checklistHidden", false); setHidden(false); }}>
        {t.showSteps}
      </button>
    );
  }
  if (!progress) return null;

  const done = { ...progress, trace: progress.request && readFlag(userId, "tracesVisited") };
  const count = STEPS.filter((s) => done[s.id]).length;
  const next = STEPS.find((s) => !done[s.id])?.id;

  return (
    <section aria-labelledby="getting-started" className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="getting-started" className="text-base font-semibold">
          {next ? t.startTitle : t.startDone}
        </h2>
        <div className="flex items-center gap-3 text-sm text-[var(--muted)]">
          <span>{t.completed} {count} / {STEPS.length}</span>
          <button type="button" className={btnGhost} onClick={() => { writeFlag(userId, "checklistHidden"); setHidden(true); }}>{t.hide}</button>
        </div>
      </div>
      <div className="my-3 h-2 rounded bg-[var(--soft)]" role="progressbar" aria-label={t.progress} aria-valuemin={0} aria-valuemax={STEPS.length} aria-valuenow={count}>
        <div className="h-2 rounded bg-gradient-to-r from-[var(--brand)] to-[var(--hue-2)]" style={{ width: `${(count / STEPS.length) * 100}%` }} />
      </div>
      <ol className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {STEPS.map((s, i) => (
          <li key={s.id} className={`flex flex-col gap-2 rounded-lg border p-4 text-sm ${done[s.id] ? "border-[var(--line)] bg-[var(--soft)]" : s.id === next ? "border-[var(--brand)] ring-1 ring-[var(--brand)]" : "border-[var(--line)]"}`}>
            <strong>{i + 1}. {t[s.title]}</strong>
            <span className="text-[var(--muted)]">{t[s.body]}</span>
            {done[s.id]
              ? <span className="mt-auto font-medium text-[var(--success)]">{t.completed}</span>
              : <Link href={s.href} className="mt-auto font-medium text-[var(--accent)] underline">{t[s.action]}</Link>}
          </li>
        ))}
      </ol>
    </section>
  );
}
