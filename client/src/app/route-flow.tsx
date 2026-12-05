"use client";

import styles from "./landing.module.css";

type Labels = { label: string; app: string; gateway: string; pii: string; small: string; medium: string; large: string; easy: string; mid: string; hard: string };

// Ba tuyến từ gateway tới model; chấm sáng chạy dọc theo đường để thấy request được định tuyến.
const ROUTES = [
  { id: "small", d: "M470 210 C 560 210, 560 90, 650 90", color: "#67e8f9", delay: "0s" },
  { id: "medium", d: "M470 210 L 650 210", color: "#a78bfa", delay: "1.1s" },
  { id: "large", d: "M470 210 C 560 210, 560 330, 650 330", color: "#f0abfc", delay: "2.2s" },
] as const;

export function RouteFlow({ t }: { t: Labels }) {
  const models = { small: [t.small, t.easy], medium: [t.medium, t.mid], large: [t.large, t.hard] };
  return (
    <svg viewBox="0 0 860 420" className={styles.flowArt} role="img" aria-label={t.label}>
      <defs>
        <linearGradient id="rf-gw" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#6d4ee0" /><stop offset="1" stopColor="#22d3ee" />
        </linearGradient>
        <filter id="rf-glow" x="-50%" y="-50%" width="200%" height="200%"><feGaussianBlur stdDeviation="6" /></filter>
      </defs>

      <path d="M190 210 L 350 210" className={styles.track} />
      {ROUTES.map((r) => <path key={r.id} id={`rf-${r.id}`} d={r.d} className={styles.track} />)}

      {/* chấm sáng: ứng dụng → gateway → từng model */}
      <g className={styles.pulses}>
        <circle r="5" fill="#e0e7ff"><animateMotion dur="1.1s" repeatCount="indefinite" path="M190 210 L 350 210" /></circle>
        {ROUTES.map((r) => (
          <g key={r.id}>
            <circle r="9" fill={r.color} opacity=".45" filter="url(#rf-glow)"><animateMotion dur="3.3s" begin={r.delay} repeatCount="indefinite" path={r.d} /></circle>
            <circle r="4.5" fill={r.color}><animateMotion dur="3.3s" begin={r.delay} repeatCount="indefinite" path={r.d} /></circle>
          </g>
        ))}
      </g>

      <g className={styles.node}>
        <rect x="30" y="170" width="160" height="80" rx="18" />
        <text x="110" y="216" textAnchor="middle">{t.app}</text>
      </g>

      <g>
        <rect x="350" y="150" width="120" height="120" rx="28" fill="url(#rf-gw)" className={styles.gateway} />
        <path d="M410 182 l18 7 v14 c0 12 -8 20 -18 24 c-10 -4 -18 -12 -18 -24 v-14 z" fill="none" stroke="#fff" strokeWidth="2.5" strokeLinejoin="round" />
        <text x="410" y="300" textAnchor="middle" className={styles.gwLabel}>{t.gateway}</text>
        <text x="410" y="322" textAnchor="middle" className={styles.gwSub}>{t.pii}</text>
      </g>

      {ROUTES.map((r, i) => {
        const y = [90, 210, 330][i];
        const [name, level] = models[r.id];
        return (
          <g key={r.id} className={styles.node}>
            <rect x="650" y={y - 32} width="180" height="64" rx="16" style={{ stroke: r.color }} />
            <circle cx="676" cy={y} r="6" fill={r.color} />
            <text x="694" y={y - 3}>{name}</text>
            <text x="694" y={y + 17} className={styles.level}>{level}</text>
          </g>
        );
      })}
    </svg>
  );
}
