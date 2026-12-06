"use client";

import { useEffect, useRef, useState } from "react";
import { flowContent } from "./content";
import { FlowScene } from "./flow-scene";
import styles from "./flow.module.css";

/** Phần cảnh 3D trong trang giới thiệu: cảnh đứng yên trong khi hai thẻ chữ lướt qua. */
export function FlowStory({ language }: { language: "vi" | "en" }) {
  const t = flowContent[language];
  const list = useRef<HTMLOListElement>(null);
  const [active, setActive] = useState(0);

  useEffect(() => {
    const items = Array.from(list.current?.children ?? []);
    const observer = new IntersectionObserver((entries) => {
      for (const entry of entries) if (entry.isIntersecting) setActive(items.indexOf(entry.target));
    }, { rootMargin: "-45% 0px -45% 0px" });
    items.forEach((item) => observer.observe(item));
    return () => observer.disconnect();
    // Đổi ngôn ngữ tạo lại các thẻ bước nên phải theo dõi lại.
  }, [language]);

  return (
    <section className={styles.story} aria-label={t.label}>
      <div className={styles.stage}>
        <FlowScene step={active} labels={t.scene} />
        <div className={styles.progress} aria-hidden="true">
          {t.steps.map(([title], i) => <i key={title} data-on={i <= active || undefined} />)}
        </div>
      </div>
      <ol className={styles.steps} ref={list}>
        {t.steps.map(([title, body], i) => (
          <li key={title} data-active={i === active || undefined}>
            <article className={styles.card}>
              <h2>{title}</h2>
              <p>{body}</p>
            </article>
          </li>
        ))}
      </ol>
    </section>
  );
}
