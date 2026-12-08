"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { ErrorNote } from "@/components/ui";
import { ApiClientError, f02Api } from "@/lib/f02Api";
import { useLanguage } from "@/lib/i18n";
import { Logo } from "@/components/icons";
import landing from "../landing.module.css";
import splash from "./splash.module.css";

// Trang đăng nhập luôn dùng tông tối, không đổi theo theme của dashboard.
const field = "h-12 w-full rounded-xl border border-white/15 bg-white/[0.06] px-3.5 text-base text-white placeholder:text-[#8a86b3] outline-none transition focus:border-[#8b6cf0] focus:bg-white/[0.09] focus:ring-4 focus:ring-[#8b6cf0]/25";
const BACKDROP = "radial-gradient(55% 45% at 80% 8%, rgba(109,78,224,0.34), transparent 70%), radial-gradient(45% 40% at 12% 95%, rgba(34,211,238,0.14), transparent 70%), #0c0b22";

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
      const dashboardQueryPath = /^\/(?:overview|playground|requests|routing-policy|guardrail-policy|trace-simulation)(?:\?[^#]*)?$/;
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

  return (
    <main className="relative isolate grid min-h-dvh place-items-center overflow-hidden p-4 text-[#f4f2ff]" style={{ background: BACKDROP }}>
      {target && <EnterSplash language={language} />}
      <div className={landing.shapes} aria-hidden="true"><i /><i /><i /><i /></div>
      <div className="relative w-full max-w-[420px]">
        <div className="mb-7 text-center">
          <h1 className="text-3xl"><Link href="/" aria-label="SmartRoute"><Logo className="text-3xl" /></Link></h1>
          <p className="text-[#a5f3fc]">{text("AI Gateway · một API cho mọi model", "AI Gateway · one API for every model")}</p>
        </div>
        <form onSubmit={submit} className="space-y-4 rounded-[20px] border border-white/10 bg-[#15132f]/80 p-9 text-[#f1efff] shadow-[0_40px_90px_rgba(4,5,24,0.6)] backdrop-blur-xl">
          <h2 className="text-2xl font-semibold">{text("Đăng nhập", "Sign in")}</h2>
          <label className="block text-sm font-medium">
            Email
            <input className={`${field} mt-1.5`} type="email" autoComplete="username" placeholder="example@gmail.com" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <div className="text-sm font-medium">
            <label htmlFor="password">{text("Mật khẩu", "Password")}</label>
            <div className="relative mt-1.5">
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
          <button className="h-12 w-full rounded-xl bg-[linear-gradient(90deg,#6d4ee0,#8b6cf0_45%,#22d3ee)] font-semibold text-white shadow-[0_14px_36px_rgba(109,78,224,0.45)] transition hover:brightness-110 disabled:opacity-60" type="submit" disabled={loading}>
            {loading ? text("Đang đăng nhập…", "Signing in…") : text("Đăng nhập", "Sign in")}
          </button>
        </form>
      </div>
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
