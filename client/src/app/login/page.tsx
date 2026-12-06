"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { ErrorNote } from "@/components/ui";
import { ApiClientError, f02Api } from "@/lib/f02Api";
import { setLanguage, useLanguage } from "@/lib/i18n";
import { Logo } from "@/components/icons";
import landing from "../landing.module.css";
import { HeroGlobe } from "../hero-globe";
import splash from "./splash.module.css";

// Trang đăng nhập chia đôi: bên trái giới thiệu trên nền chàm tím, bên phải là form trên nền sáng.
const field = "h-12 w-full rounded-xl border border-white/12 bg-white/[0.05] pl-11 text-base text-white placeholder:text-[#8a86b3] outline-none transition focus:border-[#8b6cf0] focus:bg-white/[0.08] focus:ring-4 focus:ring-[#8b6cf0]/20";

const Mark = ({ d }: { d: string }) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="h-5 w-5"><path d={d} /></svg>
);
const ICONS = {
  mail: "M4 6h16v12H4zM4 7l8 6 8-6",
  lock: "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3",
  route: "M5 12h4c3 0 3-6 6-6h4M9 12h10M9 12c3 0 3 6 6 6h4",
  shield: "M12 3l7 3v5c0 5-3.5 8-7 10-3.5-2-7-5-7-10V6z",
  chart: "M4 20h16M7 16v-4M12 16V8M17 16v-7",
};

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [showPassword, setShowPassword] = useState(false);
  const [target, setTarget] = useState<string | null>(null);
  const { language } = useLanguage();
  const text = (vi: string, en: string) => (language === "en" ? en : vi);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (loading) return;
    setLoading(true);
    setError("");
    try {
      await f02Api.login(email, password);
      const next = new URLSearchParams(window.location.search).get("next") ?? "";
      const reportPath = /^\/applications\/[A-Za-z0-9_-]+\/evaluation-reports\/[A-Za-z0-9_-]+$/;
      const dashboardQueryPath = /^\/(?:overview|playground|requests|routing-policy|guardrail-policy|policies)(?:\?[^#]*)?$/;
      const knownPage = next === "/models";
      const destination = knownPage || dashboardQueryPath.test(next) || reportPath.test(next) ? next : "/applications";
      router.prefetch(destination);
      setTarget(destination);
      const wait = matchMedia("(prefers-reduced-motion: reduce)").matches ? 300 : 1600;
      window.setTimeout(() => router.replace(destination), wait);
    } catch (err) {
      setError(
        err instanceof ApiClientError && err.status === 401
          ? text("Email hoặc mật khẩu không đúng.", "Incorrect email or password.")
          : err instanceof Error
            ? err.message
            : text("Đăng nhập không thành công.", "Sign in failed."),
      );
      setLoading(false);
    }
  }

  const eyeLabel = showPassword ? text("Ẩn mật khẩu", "Hide password") : text("Hiện mật khẩu", "Show password");

  const points: [keyof typeof ICONS, string, string][] = [
    ["route", text("Định tuyến theo độ khó", "Routing by difficulty"), text("Mỗi yêu cầu tới model phù hợp, có model dự phòng khi gặp lỗi.", "Each request reaches the right model, with fallbacks on errors.")],
    ["shield", text("Bảo vệ dữ liệu", "Data protection"), text("Che PII và khóa bí mật trước khi gửi ra nhà cung cấp.", "PII and secrets are masked before reaching providers.")],
    ["chart", text("Giám sát tập trung", "Central monitoring"), text("Trace, độ trễ và chi phí của mọi lượt gọi ở một nơi.", "Traces, latency and cost of every call in one place.")],
  ];

  return (
    <main className="grid min-h-dvh bg-[#0c0b22] text-[#f1efff] lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {target && <EnterSplash language={language} />}
      <section className="relative isolate hidden overflow-hidden bg-[linear-gradient(135deg,#12163a_0%,#231c4c_52%,#3a1f59_100%)] p-12 text-[#f4f2ff] lg:flex lg:flex-col">
        <div className={landing.shapes} aria-hidden="true"><i /><i /><i /><i /></div>
        <HeroGlobe />
        <Link href="/" aria-label="SmartRoute" className="text-2xl"><Logo /></Link>
        <div className="mt-auto max-w-md">
          <p className="text-sm font-semibold uppercase tracking-[0.14em] text-[#a5f3fc]">AI Gateway</p>
          <h2 className="mt-3 text-4xl font-bold leading-tight">{text("Một đầu mối cho mọi mô hình ngôn ngữ.", "One control point for every language model.")}</h2>
          <ul className="mt-8 space-y-5">
            {points.map(([icon, title, body]) => (
              <li key={icon} className="flex gap-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-white/15 bg-white/10 text-[#a5f3fc]"><Mark d={ICONS[icon]} /></span>
                <span><strong className="block">{title}</strong><span className="text-sm text-[#cbc5ee]">{body}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="mt-12 text-xs text-[#a39ccf]">SmartRoute · P-135</p>
      </section>

      <section className="relative isolate flex flex-col overflow-hidden bg-[radial-gradient(60%_50%_at_80%_10%,rgba(109,78,224,0.28),transparent_70%),radial-gradient(50%_40%_at_10%_95%,rgba(34,211,238,0.14),transparent_70%),#0c0b22] px-6 py-6 sm:px-12">
        <div className="flex items-center justify-between gap-3 text-sm">
          <Link href="/" className="inline-flex min-h-11 items-center gap-2 text-[#bbb5df] hover:text-white">
            <span aria-hidden="true">←</span> {text("Trang chủ", "Home")}
          </Link>
          <Link href="/" aria-label="SmartRoute" className="text-xl lg:hidden"><Logo /></Link>
          <button type="button" onClick={() => setLanguage(language === "vi" ? "en" : "vi")}
            className="min-h-11 rounded-full border border-white/15 bg-white/5 px-4 font-semibold text-[#e5e2ff] hover:bg-white/10">
            {language === "vi" ? "EN" : "VI"}
          </button>
        </div>

        <div className="m-auto w-full max-w-[420px] rounded-3xl border border-white/10 bg-white/[0.04] p-8 shadow-[0_40px_90px_rgba(4,5,24,0.55)] backdrop-blur-xl sm:p-10">
          <h1 className="text-3xl font-bold tracking-tight">{text("Chào mừng trở lại", "Welcome back")}</h1>
          <p className="mt-2 text-[#bbb5df]">{text("Đăng nhập để quản lý ứng dụng, policy và theo dõi Gateway.", "Sign in to manage applications, policies and monitor the Gateway.")}</p>

          <form onSubmit={submit} className="mt-8 space-y-5">
            <div className="text-sm font-medium">
              <label htmlFor="email">Email</label>
              <div className="relative mt-1.5">
                <span className="pointer-events-none absolute inset-y-0 left-3.5 grid place-items-center text-[#8a86b3]"><Mark d={ICONS.mail} /></span>
                <input id="email" className={field} type="email" autoComplete="username" placeholder="example@gmail.com" required value={email} onChange={(e) => setEmail(e.target.value)} />
              </div>
            </div>
            <div className="text-sm font-medium">
              <label htmlFor="password">{text("Mật khẩu", "Password")}</label>
              <div className="relative mt-1.5">
                <span className="pointer-events-none absolute inset-y-0 left-3.5 grid place-items-center text-[#8a86b3]"><Mark d={ICONS.lock} /></span>
                <input id="password" className={`${field} pr-12`} type={showPassword ? "text" : "password"} autoComplete="current-password" placeholder={text("Nhập mật khẩu", "Enter your password")} required value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" aria-label={eyeLabel} title={eyeLabel} onClick={() => setShowPassword((v) => !v)} className="absolute inset-y-0 right-0 grid w-12 place-items-center rounded-r-xl text-[#bbb5df] hover:text-white">
                  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
                    {showPassword ? (
                      <>
                        <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z" />
                        <circle cx="12" cy="12" r="3" />
                      </>
                    ) : (
                      <path d="M2 9c3 4 6 6 10 6s7-2 10-6M5 13l-2 3M12 15v4M19 13l2 3" />
                    )}
                  </svg>
                </button>
              </div>
            </div>
            <ErrorNote message={error} />
            <button type="submit" disabled={loading}
              className="h-12 w-full rounded-xl bg-[linear-gradient(90deg,#6d4ee0,#8b6cf0_45%,#22d3ee)] font-semibold text-white shadow-[0_14px_36px_rgba(109,78,224,0.45)] transition hover:brightness-110 disabled:opacity-60">
              {loading ? text("Đang đăng nhập…", "Signing in…") : text("Đăng nhập", "Sign in")}
            </button>
          </form>
        </div>
      </section>
    </main>
  );
}

/** Màn hình chờ sau khi đăng nhập: logo, vòng sáng chạy một vòng rồi vào dashboard. */
function EnterSplash({ language }: { language: string }) {
  return (
    <div role="status" aria-live="polite" className={splash.splash}>
      <div className={splash.stack}>
        <div className={splash.badge}>
          <svg viewBox="0 0 120 120" className={splash.ring} aria-hidden="true">
            <defs>
              <linearGradient id="splash-ring" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#8b6cf0" /><stop offset="1" stopColor="#22d3ee" />
              </linearGradient>
            </defs>
            <circle cx="60" cy="60" r="54" className={splash.track} />
            <circle cx="60" cy="60" r="54" pathLength={100} stroke="url(#splash-ring)" className={splash.progress} />
          </svg>
          <svg viewBox="0 0 32 32" aria-hidden="true" className={splash.logo}>
            <rect width="32" height="32" rx="9" fill="#6d4ee0" />
            <g fill="none" stroke="#fff" strokeWidth="2.4" strokeLinecap="round"><path d="M8 16h5c3 0 3-7 6-7h4M13 16h10M13 16c3 0 3 7 6 7h4" /></g>
            <circle cx="8" cy="16" r="2.4" fill="#22d3ee" />
          </svg>
        </div>
        <p className={splash.name}>Smart<span>Route</span></p>
        <p className={splash.hint}>{language === "en" ? "Opening your workspace…" : "Đang mở không gian làm việc…"}</p>
      </div>
    </div>
  );
}
