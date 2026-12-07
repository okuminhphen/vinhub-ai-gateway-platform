"use client";

import Link from "next/link";
import { btnGhost, btnPrimary } from "@/components/ui";
import { useLanguage } from "@/lib/i18n";

export const TOUR_STEPS = [
  { href: "/applications", title: "tour1Title", body: "tour1Body" },
  { href: "/playground", title: "tour2Title", body: "tour2Body" },
  { href: "/requests", title: "tour3Title", body: "tour3Body" },
  { href: "/overview", title: "tour4Title", body: "tour4Body" },
] as const;

export function GuidedTour({ step, onStep, onClose }: { step: number; onStep: (step: number) => void; onClose: () => void }) {
  const { t } = useLanguage();
  const current = TOUR_STEPS[step];
  const last = step === TOUR_STEPS.length - 1;
  return (
    <div
      role="region"
      aria-label={t.guideTitle}
      onKeyDown={(e) => e.key === "Escape" && onClose()}
      className="mb-4 w-full rounded-xl border border-[var(--brand)] bg-[var(--surface)] p-3 text-sm md:fixed md:bottom-4 md:right-4 md:z-40 md:mb-0 md:w-[340px] md:p-5 md:shadow-xl"
    >
      <p className="text-xs text-[var(--muted)]">{t.step} {step + 1} / {TOUR_STEPS.length}</p>
      <h2 className="mt-1 text-base font-semibold">{t[current.title]}</h2>
      <p className="mt-2 leading-6">{t[current.body]}</p>
      <Link href={current.href} className="mt-2 inline-block font-medium text-[var(--accent)] underline">{t.openSection}</Link>
      <div className="mt-4 flex items-center justify-between gap-2">
        <button type="button" className={btnGhost} onClick={onClose}>{t.skip}</button>
        <div className="flex gap-2">
          {step > 0 && <button type="button" className={btnGhost} onClick={() => onStep(step - 1)}>{t.back}</button>}
          <button type="button" className={btnPrimary} onClick={() => (last ? onClose() : onStep(step + 1))}>{last ? t.finish : t.next}</button>
        </div>
      </div>
    </div>
  );
}
