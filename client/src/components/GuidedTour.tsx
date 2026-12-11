"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { btnGhost, btnPrimary } from "@/components/ui";
import { useLanguage } from "@/lib/i18n";

export const TOUR_STEPS = [
  { href: "/applications", title: "tour1Title", body: "tour1Body" },
  { href: "/playground", title: "tour2Title", body: "tour2Body" },
  { href: "/requests", title: "tour3Title", body: "tour3Body" },
  { href: "/overview", title: "tour4Title", body: "tour4Body" },
] as const;

export function GuidedTour({ step, menuOpen, onStep, onClose }: {
  step: number;
  menuOpen: boolean;
  onStep: (step: number) => void;
  onClose: () => void;
}) {
  const { t } = useLanguage();
  const current = TOUR_STEPS[step];
  const last = step === TOUR_STEPS.length - 1;
  const card = useRef<HTMLDivElement>(null);
  const [spotlight, setSpotlight] = useState<{ left: number; top: number; right: number; bottom: number }>();

  useEffect(() => {
    const link = document.querySelector<HTMLElement>(`[data-tour-target="${current.href}"]`);
    const menu = document.querySelector<HTMLElement>("[data-tour-menu]");
    const target = () => link?.getClientRects().length ? link : menu;
    const update = () => {
      const rect = target()?.getBoundingClientRect();
      if (!rect || !rect.width || rect.bottom <= 0 || rect.top >= window.innerHeight) {
        setSpotlight(undefined);
        return;
      }
      setSpotlight({
        left: Math.max(0, rect.left - 3),
        top: Math.max(0, rect.top - 3),
        right: Math.min(window.innerWidth, rect.right + 3),
        bottom: Math.min(window.innerHeight, rect.bottom + 3),
      });
    };
    target()?.scrollIntoView({ block: "nearest", inline: "nearest" });
    const observer = new ResizeObserver(update);
    if (link) observer.observe(link);
    if (menu) observer.observe(menu);
    update();
    window.addEventListener("resize", update);
    window.addEventListener("scroll", update, true);
    return () => {
      observer.disconnect();
      window.removeEventListener("resize", update);
      window.removeEventListener("scroll", update, true);
    };
  }, [current.href, menuOpen]);

  useEffect(() => {
    const previousFocus = document.activeElement;
    card.current?.focus();
    return () => { if (previousFocus instanceof HTMLElement) previousFocus.focus(); };
  }, []);

  useEffect(() => {
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKey);
    return () => window.removeEventListener("keydown", handleKey);
  }, [onClose]);

  if (typeof document === "undefined") return null;
  const cutout = spotlight && `polygon(evenodd, 0 0, 100% 0, 100% 100%, 0 100%, 0 0, ${spotlight.left}px ${spotlight.top}px, ${spotlight.left}px ${spotlight.bottom}px, ${spotlight.right}px ${spotlight.bottom}px, ${spotlight.right}px ${spotlight.top}px, ${spotlight.left}px ${spotlight.top}px)`;
  const mobileCardPosition = spotlight && spotlight.bottom > window.innerHeight / 2
    ? "top-3 md:top-auto"
    : "bottom-3";

  return createPortal(
    <>
      <div aria-hidden="true" data-tour-scrim className="fixed inset-0 z-50 bg-black/70" style={{ clipPath: cutout || undefined }} />
      {spotlight && (
        <div aria-hidden="true" className="pointer-events-none fixed z-50 rounded-lg ring-2 ring-[var(--brand)]" style={{
          left: spotlight.left, top: spotlight.top,
          width: spotlight.right - spotlight.left, height: spotlight.bottom - spotlight.top,
        }} />
      )}
      <div
        ref={card}
        role="region"
        aria-label={t.guideTitle}
        tabIndex={-1}
        className={`fixed inset-x-3 ${mobileCardPosition} z-[51] max-h-[calc(50dvh-1rem)] overflow-y-auto rounded-xl border border-[var(--brand)] bg-[var(--surface)] p-4 text-sm shadow-xl outline-none md:inset-x-auto md:bottom-4 md:right-4 md:w-[340px] md:p-5`}
      >
        <p className="text-xs text-[var(--muted)]">{t.step} {step + 1} / {TOUR_STEPS.length}</p>
        <h2 aria-live="polite" className="mt-1 text-base font-semibold">{t[current.title]}</h2>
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
    </>,
    document.body,
  );
}
