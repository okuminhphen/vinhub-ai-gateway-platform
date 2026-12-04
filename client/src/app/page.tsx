"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { useThemePreference } from "@/components/ThemeToggle";
import { Logo } from "@/components/icons";
import { setLanguage, useLanguage } from "@/lib/i18n";
import { landingContent } from "./landing-content";
import styles from "./landing.module.css";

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

const Shapes = () => (
  <div className={styles.shapes} aria-hidden="true"><i /><i /><i /><i /></div>
);

export default function LandingPage() {
  const [, setTheme] = useThemePreference();
  const { language } = useLanguage();
  const t = landingContent[language];
  const root = useReveal();

  return (
    <div className={styles.page} id="top" lang={language} ref={root}>
      <div className={styles.hero}>
        <Shapes />
        <header className={styles.header}>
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
          <figure className={styles.window}>
            <figcaption>
              <span className={styles.dots} aria-hidden="true"><i /><i /><i /></span>
              <span>{t.preview.title}</span>
              <small>{t.preview.note}</small>
            </figcaption>
            <div className={styles.appBody}>
              <div className={styles.appMain}>
                <div className={styles.selects}><span>{t.preview.app}</span><span>{t.preview.mode}</span></div>
                <p className={styles.prompt}>{t.preview.request}</p>
                <p className={styles.answer}>{t.preview.answer}</p>
              </div>
              <div className={styles.decision}>
                <strong>{t.preview.panel}</strong>
                <dl>{t.preview.rows.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>
              </div>
            </div>
          </figure>
        </div>
      </div>

      <section id="compare" className={styles.wrap}>
        <div className={styles.heading} data-reveal><h2>{t.compareTitle}</h2><p>{t.compareLead}</p></div>
        <div className={styles.compare}>
          {[t.before, t.after].map(([title, ...items], i) => (
            <div key={i} className={i ? styles.after : styles.before} data-reveal>
              <h3>{title}</h3>
              <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
            </div>
          ))}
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
        <div className={styles.caps}>
          {t.caps.map(([title, body]) => <div key={title} data-reveal><article className={styles.card}><h3>{title}</h3><p>{body}</p></article></div>)}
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
