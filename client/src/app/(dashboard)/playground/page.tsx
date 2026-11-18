"use client";

import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { RoutingDecisionPanel } from "@/components/RoutingDecisionPanel";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import type { Application, Completion } from "@/lib/f02Api";

const MAX_PROMPT = 5000;
const msg = (e: unknown) => (e instanceof Error ? e.message : "Có lỗi xảy ra.");

export default function PlaygroundPage() {
  const [apps, setApps] = useState<Application[] | null>(null);
  const [appId, setAppId] = useState("");
  const [prompt, setPrompt] = useState("");
  const [result, setResult] = useState<Completion | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const inFlight = useRef(false);

  useEffect(() => {
    let live = true;
    f02Api
      .listApps()
      .then((list) => {
        if (!live) return;
        setApps(list);
        setAppId((cur) => cur || list.find((a) => a.status === "active")?.id || list[0]?.id || "");
      })
      .catch((e) => {
        if (!live) return;
        setError(msg(e));
        setApps([]);
      });
    return () => {
      live = false;
    };
  }, []);

  const app = apps?.find((a) => a.id === appId);
  const text = prompt.trim();
  const canSend = !!app && app.status === "active" && text.length > 0 && text.length <= MAX_PROMPT && !loading;

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!canSend || inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    setError("");
    setResult(null);
    try {
      // Prompt được giữ nguyên trong ô nhập dù thành công hay lỗi để thử lại
      setResult(await f02Api.playground(appId, [{ role: "user", content: text }]));
    } catch (err) {
      setError(msg(err));
    }
    inFlight.current = false;
    setLoading(false);
  }

  const answer = result?.choices[0]?.message.content;
  const meta = result?.gateway_metadata ?? null;

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">API Playground</h1>
          <p className="text-sm text-[var(--muted)]">Thử Auto Routing bằng danh tính ứng dụng của bạn.</p>
        </div>
        <div className="flex items-center gap-3">
          <label className="text-sm">
            Application
            <select className={`${input} mt-1 min-w-48`} value={appId} onChange={(e) => setAppId(e.target.value)} disabled={loading}>
              {(apps ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                  {a.status !== "active" ? " (disabled)" : ""}
                </option>
              ))}
            </select>
          </label>
          <span className="rounded-md bg-[var(--soft)] px-3 py-2 text-sm font-medium" title="Backend đặt model=auto">
            Routing mode: AUTO
          </span>
        </div>
      </div>

      {apps && apps.length === 0 && !error && (
        <Card>
          <p className="text-sm">Bạn chưa có application nào. Hãy tạo một application ở trang Applications &amp; Keys trước.</p>
        </Card>
      )}
      {app && app.status !== "active" && (
        <p className="rounded-md bg-[var(--review)] px-3 py-2 text-sm">Application này đang bị tắt nên không thể gửi request.</p>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <Card className="space-y-3">
          <form onSubmit={send} className="space-y-3">
            <label className="block text-sm font-medium">
              Prompt
              <textarea
                className={`${input} mt-1 min-h-32`}
                value={prompt}
                maxLength={MAX_PROMPT}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Phân tích nguyên nhân lỗi 502 trong hệ microservices…"
              />
            </label>
            <div className="flex items-center gap-2">
              <button type="submit" className={btnPrimary} disabled={!canSend}>
                {loading ? "Sending…" : "Send Request"}
              </button>
              {(result || error) && !loading && (
                <button
                  type="button"
                  className={btnGhost}
                  onClick={() => {
                    setResult(null);
                    setError("");
                  }}
                >
                  Clear result
                </button>
              )}
            </div>
          </form>
          <ErrorNote message={error} />
          <div>
            <h2 className="mb-1 text-sm font-medium">Answer</h2>
            <div
              className="min-h-24 whitespace-pre-wrap rounded-md border border-[var(--line)] bg-[var(--canvas)] p-3 text-sm"
              aria-live="polite"
            >
              {loading ? "Đang chờ phản hồi…" : (answer ?? <span className="text-[var(--muted)]">Chưa có phản hồi.</span>)}
            </div>
          </div>
        </Card>

        <div className="space-y-3">
          <RoutingDecisionPanel meta={loading ? null : meta} />
          {meta && (
            <button
              className={`${btnGhost} w-full`}
              disabled
              title="Trang Request Traces (F04) chưa có. Mã request ở trên dùng để mở trace sau khi F04 sẵn sàng."
            >
              View Trace (chờ F04)
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
