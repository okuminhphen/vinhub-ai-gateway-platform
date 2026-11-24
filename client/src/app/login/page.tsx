"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import type { FormEvent } from "react";
import { ErrorNote, btnPrimary, input } from "@/components/ui";
import { ApiClientError, f02Api } from "@/lib/f02Api";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (loading) return;
    setLoading(true);
    setError("");
    try {
      await f02Api.login(email, password);
      const next = new URLSearchParams(window.location.search).get("next") ?? "";
      const reportPath = /^\/applications\/[A-Za-z0-9_-]+\/evaluation-reports\/[A-Za-z0-9_-]+$/;
      const dashboardQueryPath = /^\/(?:playground|requests|evaluations|policies)(?:\?[^#]*)?$/;
      const knownPage = ["/overview", "/models"].includes(next);
      router.replace(knownPage || dashboardQueryPath.test(next) || reportPath.test(next) ? next : "/applications");
    } catch (err) {
      setError(
        err instanceof ApiClientError && err.status === 401
          ? "Email hoặc mật khẩu không đúng."
          : err instanceof Error
            ? err.message
            : "Đăng nhập không thành công.",
      );
      setLoading(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center p-4">
      <div className="w-full max-w-sm">
        <h1 className="mb-6 text-center text-2xl font-semibold text-[var(--accent)]">SmartRoute AI Gateway</h1>
        <form onSubmit={submit} className="space-y-4 rounded-lg border border-[var(--line)] bg-[var(--surface)] p-6">
          <h2 className="text-lg font-semibold">Sign in</h2>
          <label className="block text-sm">
            Email
            <input className={`${input} mt-1`} type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label className="block text-sm">
            Password
            <input className={`${input} mt-1`} type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
          </label>
          <ErrorNote message={error} />
          <button className={`${btnPrimary} w-full`} type="submit" disabled={loading}>
            {loading ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>
    </main>
  );
}
