"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { useThemePreference } from "@/components/ThemeToggle";
import { Logo } from "@/components/icons";
import { setLanguage, useLanguage } from "@/lib/i18n";
import { landingContent } from "./landing-content";
import styles from "./landing.module.css";
import { RouteFlow } from "./route-flow";
import { HeroGlobe } from "./hero-globe";

const SECTIONS = ["compare", "flow", "capabilities", "faq"];

/** Hiện dần các khối có data-reveal khi cuộn tới. Không có JavaScript thì mọi nội dung vẫn hiển thị. */
function useReveal() {
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const nodes = Array.from(root.current?.querySelectorAll<HTMLElement>("[data-reveal]") ?? []);
    if (!("IntersectionObserver" in window)) return;
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        (entry.target as HTMLElement).dataset.reveal = "shown";
        observer.unobserve(entry.target);
      }
    }, { threshold: 0.15 });
    for (const node of nodes) {
      if (node.dataset.reveal === "shown") continue;
      node.dataset.reveal = "hidden";
      observer.observe(node);
    }
    return () => observer.disconnect();
  });
  return root;
}

/** Từng từ của tiêu đề trồi lên lần lượt. */
function Words({ text, from = 0 }: { text: string; from?: number }) {
  return text.split(" ").map((word, i) => (
    <span key={i + word} className={styles.word}>
      <span style={{ animationDelay: `${(from + i) * 90}ms` }}>{word}</span>{" "}
    </span>
  ));
}

/** Số chạy từ 0 tới giá trị khi khối đi vào màn hình. */
function CountUp({ value }: { value: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [shown, setShown] = useState(value);
  useEffect(() => {
    const node = ref.current;
    if (!node || !("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0;
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) return;
      observer.disconnect();
      const start = performance.now();
      const step = (now: number) => {
        const p = Math.min(1, (now - start) / 900);
        setShown(Math.max(1, Math.round(value * (1 - (1 - p) ** 3))));
        if (p < 1) frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    }, { threshold: 0.6 });
    observer.observe(node);
    return () => { observer.disconnect(); cancelAnimationFrame(frame); };
  }, [value]);
  return <span ref={ref}>{shown}</span>;
}

/** Khung sơ đồ nghiêng 3D theo vị trí chuột. */
function tilt(event: PointerEvent<HTMLElement>) {
  const box = event.currentTarget.getBoundingClientRect();
  event.currentTarget.style.setProperty("--rx", `${((event.clientY - box.top) / box.height - 0.5) * -10}deg`);
  event.currentTarget.style.setProperty("--ry", `${((event.clientX - box.left) / box.width - 0.5) * 14}deg`);
}
function untilt(event: PointerEvent<HTMLElement>) {
  event.currentTarget.style.removeProperty("--rx");
  event.currentTarget.style.removeProperty("--ry");
}

/** Viền thẻ sáng theo vị trí con trỏ. */
function spotlight(event: PointerEvent<HTMLElement>) {
  const card = (event.target as HTMLElement).closest<HTMLElement>("[data-spot]");
  if (!card) return;
  const box = card.getBoundingClientRect();
  card.style.setProperty("--x", `${event.clientX - box.left}px`);
  card.style.setProperty("--y", `${event.clientY - box.top}px`);
}

const Shapes = () => (
  <div className={styles.shapes} aria-hidden="true"><i /><i /><i /><i /></div>
);

export default function LandingPage() {
  const [, setTheme] = useThemePreference();
  const { language } = useLanguage();
  const t = landingContent[language];
  const root = useReveal();
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  return (
    <div className={styles.page} id="top" lang={language} ref={root}>
      <div className={styles.hero}>
        <Shapes />
        <HeroGlobe />
        <header className={styles.header} data-scrolled={scrolled || undefined}>
          <div className={styles.headerInner}>
          <Link href="/" className={styles.brand}><Logo /></Link>
          <nav aria-label="SmartRoute" className={styles.nav}>
            {SECTIONS.map((id, i) => <a key={id} href={"#" + id}>{t.nav[i]}</a>)}
          </nav>
          <div className={styles.tools}>
            <button type="button" className={styles.chip} onClick={() => setLanguage(language === "vi" ? "en" : "vi")}>
              {language === "vi" ? "EN" : "VI"}
            </button>
            <button type="button" className={styles.chip} aria-label={t.theme} title={t.theme}
              onClick={() => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark")}>
              <span aria-hidden="true">◐</span>
            </button>
            <Link href="/login" className={styles.chip}>{t.signIn}</Link>
          </div>
          </div>
        </header>

        <section className={styles.intro}>
          <p className={styles.pill}>{t.pill}</p>
          <h1 className={styles.title} key={language}>
            <Words text={t.title} />
            <span className={styles.accent}><Words text={t.accent} from={t.title.split(" ").length} /></span>
          </h1>
          <p className={styles.lead}>{t.lead}</p>
          <div className={styles.actions}>
            <Link href="/login" className={styles.primary}>{t.start}</Link>
            <a href="#flow" className={styles.secondary}>{t.how}</a>
          </div>
          <ul className={styles.facts}>{t.facts.map((fact) => <li key={fact}>{fact}</li>)}</ul>
        </section>

        <div className={styles.stage}>
          <div className={styles.flowFrame} onPointerMove={tilt} onPointerLeave={untilt}><RouteFlow t={t.diagram} /></div>
        </div>
      </div>

      <section className={styles.stats} aria-label="SmartRoute">
        {t.stats.map(([value, unit, label]) => (
          <div key={label} data-reveal>
            <strong><CountUp value={value} /> <span className={styles.unit}>{unit}</span></strong>
            <p>{label}</p>
          </div>
        ))}
      </section>

      <section id="compare" className={styles.darkBand}>
        <div className={styles.wrap}>
        <div className={styles.heading} data-reveal><h2>{t.compareTitle}</h2><p>{t.compareLead}</p></div>
        <div className={styles.compare}>
          {[t.before, t.after].map(([title, ...items], i) => (
            <div key={i} className={i ? styles.after : styles.before} data-reveal>
              <h3>{title}</h3>
              <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          ))}
        </div>
        </div>
      </section>

      <section id="flow" className={styles.band}>
        <div className={styles.wrap}>
          <div className={styles.heading} data-reveal><h2>{t.flowTitle}</h2></div>
          <ol className={styles.flow}>
            {t.flow.map(([title, body, lines], i) => (
              <li key={i}>
                <div data-reveal>
                  <span className={styles.number}>0{i + 1}</span>
                  <h3>{title}</h3>
                  <p>{body}</p>
                </div>
                <div className={styles.code} data-reveal>
                  {lines.map((line, n) => <code key={line} style={{ transitionDelay: `${200 + n * 180}ms` }}>{line}</code>)}
                </div>
              </li>
            ))}
          </ol>
        </div>
      </section>

      <section id="capabilities" className={styles.wrap}>
        <div className={styles.heading} data-reveal><h2>{t.capTitle}</h2></div>
        <div className={styles.bento} onPointerMove={spotlight}>
          {t.caps.map(([title, body], i) => (
            <article key={title} data-reveal data-spot className={`${styles.card} ${styles.tile} ${[1, 3, 4].includes(i) ? styles.tileWide : ""}`}>
              <h3>{title}</h3><p>{body}</p>
              {i === 1 && (
                <figure className={styles.mini} aria-label={t.bentoNote}>
                  <p className={styles.prompt}>{t.preview.request}</p>
                  <p className={styles.answer}>{t.preview.answer}</p>
                  <dl>{t.preview.rows.slice(0, 2).map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
                </figure>
              )}
              {i === 3 && (
                <div className={styles.bars} aria-hidden="true">
                  {[38, 62, 45, 80, 56, 92, 70].map((h, n) => <i key={n} style={{ height: `${h}%`, animationDelay: `${n * 80}ms` }} />)}
                </div>
              )}
            </article>
          ))}
        </div>
      </section>

      <section className={styles.band}>
        <div className={styles.wrap}>
          <div className={styles.heading} data-reveal><h2>{t.rolesTitle}</h2></div>
          <div className={styles.roles}>
            {t.roles.map(([role, tag, body]) => (
              <article key={role} className={styles.card} data-reveal><small>{tag}</small><h3>{role}</h3><p>{body}</p></article>
            ))}
          </div>
        </div>
      </section>

      <section id="faq" className={`${styles.wrap} ${styles.faq}`}>
        <div className={styles.heading} data-reveal><h2>{t.faqTitle}</h2></div>
        {t.faq.map(([question, answer]) => <details key={question} data-reveal><summary>{question}</summary><p>{answer}</p></details>)}
      </section>

      <div className={styles.end}>
        <Shapes />
        <section className={styles.cta} data-reveal>
          <h2>{t.endTitle}</h2>
          <p>{t.endText}</p>
          <div className={styles.actions}>
            <Link href="/login" className={styles.primary}>{t.signIn}</Link>
            <a href="#top" className={styles.secondary}>{t.top}</a>
          </div>
        </section>
        <footer className={styles.footer}>
          <span className={styles.footBrand}><Logo /> <span>· P-135</span></span>
          <nav aria-label="Footer">{SECTIONS.map((id, i) => <a key={id} href={"#" + id}>{t.nav[i]}</a>)}</nav>
        </footer>
      </div>
    </div>
  );
}
