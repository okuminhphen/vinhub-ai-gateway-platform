"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { PointerEvent } from "react";
import { useThemePreference } from "@/components/ThemeToggle";
import { Logo } from "@/components/icons";
import { APP_NAME } from "@/lib/brand";
import { setLanguage, useLanguage } from "@/lib/i18n";
import { landingContent } from "./landing-content";
import styles from "./landing.module.css";
import { HeroGlobe } from "./hero-globe";
import { FlowStory } from "./_flow/flow-story";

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
  }, []);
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

const VALUE_ICONS: Record<string, string> = {
  hub: "M12 4v4M12 16v4M4 12h4M16 12h4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  speed: "M4 16a8 8 0 1 1 16 0M12 16l4-5",
  shield: "M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z",
  chart: "M4 20h16M7 16v-4M12 16V8M17 16v-7",
  pulse: "M3 12h4l2-5 4 10 2-5h6",
  check: "M9 12l2 2 4-4M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z",
};

/** Thẻ nghiêng 3D theo chuột và vệt sáng đi theo con trỏ. */
function tilt(event: PointerEvent<HTMLElement>) {
  const card = (event.target as HTMLElement).closest<HTMLElement>("[data-tilt]");
  if (!card || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const box = card.getBoundingClientRect();
  const x = (event.clientX - box.left) / box.width, y = (event.clientY - box.top) / box.height;
  card.style.setProperty("--x", `${x * 100}%`);
  card.style.setProperty("--y", `${y * 100}%`);
  card.style.setProperty("--rx", `${(0.5 - y) * 10}deg`);
  card.style.setProperty("--ry", `${(x - 0.5) * 12}deg`);
}
function untilt(event: PointerEvent<HTMLElement>) {
  const card = (event.target as HTMLElement).closest<HTMLElement>("[data-tilt]");
  card?.style.removeProperty("--rx");
  card?.style.removeProperty("--ry");
}

const Shapes = () => <div className={styles.shapes} aria-hidden="true"><i /><i /><i /><i /></div>;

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
      <header className={styles.header} data-scrolled={scrolled || undefined}>
        <div className={styles.headerInner}>
          <Link href="/" className={styles.brand}><Logo /></Link>
          <nav aria-label={APP_NAME} className={styles.nav}>
            {["values", "audience", "faq"].map((id, i) => <a key={id} href={"#" + id}>{t.nav[i]}</a>)}
          </nav>
          <div className={styles.tools}>
            <button type="button" className={styles.chip}
              aria-label={language === "vi" ? "VI · Chuyển sang tiếng Anh" : "EN · Switch to Vietnamese"}
              onClick={() => setLanguage(language === "vi" ? "en" : "vi")}>
              {language.toUpperCase()}
            </button>
            <button type="button" className={styles.chip} aria-label={t.theme} title={t.theme}
              onClick={() => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark")}>
              <span aria-hidden="true">◐</span>
            </button>
            <Link href="/login" className={styles.chip}>{t.signIn}</Link>
          </div>
        </div>
      </header>

      <section className={styles.hero}>
        <Shapes />
        <HeroGlobe />
        <div className={styles.intro}>
          <p className={styles.pill}>{t.pill}</p>
          <h1 className={styles.title} key={language}>
            <Words text={t.title} />
            <span className={styles.accent}><Words text={t.accent} from={t.title.split(" ").length} /></span>
          </h1>
          <p className={styles.lead}>{t.lead}</p>
          <div className={styles.actions}>
            <Link href="/login" className={styles.primary}>{t.start}</Link>
            <a href="#values" className={styles.secondary}>{t.more}</a>
          </div>
        </div>
      </section>

      <section id="values" className={`${styles.wrap} ${styles.valuesSection}`}>
        <div className={styles.heading} data-reveal><h2>{t.valuesTitle}</h2><p>{t.valuesLead}</p></div>
        <div className={styles.values} onPointerMove={tilt} onPointerOut={untilt}>
          {t.values.map(([icon, title, body], i) => (
            <article key={title} className={`${styles.card} ${styles.glow}`} data-reveal data-tilt style={{ transitionDelay: `${(i % 3) * 90}ms` }}>
              <span className={styles.icon} aria-hidden="true">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={VALUE_ICONS[icon]} /></svg>
              </span>
              <h3>{title}</h3>
              <p>{body}</p>
            </article>
          ))}
        </div>
      </section>

      <FlowStory language={language} />

      <section id="audience" className={styles.aurora}>
        <div className={styles.lights} aria-hidden="true"><i /><i /><i /></div>
        <div className={styles.wrap}>
          <div className={styles.heading} data-reveal><h2>{t.audienceTitle}</h2></div>
          <div className={styles.audience} onPointerMove={tilt} onPointerOut={untilt}>
            {t.audience.map(([group, title, body], i) => (
              <article key={group} className={styles.glass} data-reveal data-tilt style={{ transitionDelay: `${i * 120}ms` }}>
                <span className={styles.index} aria-hidden="true">0{i + 1}</span>
                <small>{group}</small>
                <h3>{title}</h3>
                <p>{body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section id="faq" className={`${styles.wrap} ${styles.faq}`}>
        <div className={styles.faqIntro} data-reveal>
          <h2>{t.faqTitle}</h2>
          <p>{t.faqLead}</p>
          <Link href="/login" className={styles.faqLink}>{t.signIn} →</Link>
        </div>
        <div className={styles.faqList}>
          {t.faq.map(([question, answer], i) => (
            <details key={question} data-reveal name="faq" open={i === 0}>
              <summary>{question}</summary>
              <p>{answer}</p>
            </details>
          ))}
        </div>
      </section>

      <div className={styles.end}>
        <Shapes />
        <section className={styles.cta} data-reveal>
          <h2>{t.endTitle}</h2>
          <p>{t.endText}</p>
          <div className={styles.actions}>
            <Link href="/login" className={styles.primary}>{t.start}</Link>
          </div>
        </section>
        <footer className={styles.footer}>
          <span className={styles.footBrand}><Logo /> <span>· P-135</span></span>
          <div style={{ display: "flex", gap: "1.25rem", alignItems: "center" }}>
            <Link href="/privacy">{language === "vi" ? "Chính sách dữ liệu" : "Privacy"}</Link>
            <a href="#top">{language === "vi" ? "Về đầu trang" : "Back to top"}</a>
          </div>
        </footer>
      </div>
    </div>
  );
}
