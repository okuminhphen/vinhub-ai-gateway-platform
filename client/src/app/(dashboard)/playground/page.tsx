"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { RoutingDecisionPanel } from "@/components/RoutingDecisionPanel";
import { useDisplayNames } from "@/components/DisplayNames";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import type { Application, Completion } from "@/lib/f02Api";
import { requestTraceHref } from "@/lib/observability";
import { tr } from "@/lib/i18n";

const MAX_PROMPT = 5000;
const PROMPT_EXAMPLES = [
  {
    get label() { return tr("Tính hạn phản hồi SLA", "Compute SLA deadline"); },
    text: "Ticket INC-204 được tạo lúc 09:10. Theo SLA, bộ phận IT phải phản hồi trong 30 phút kể từ lúc tạo ticket. Hạn phản hồi là mấy giờ? Chỉ trả lời theo định dạng HH:mm.",
  },
  {
    get label() { return tr("Bàn giao ticket cuối ca", "End-of-shift handover"); },
    text: "Ghi chú cuối ca: INC-204 VPN đã khôi phục và ticket đã đóng; INC-207 máy in tầng 3 chưa xử lý, Linh kiểm tra lúc 14:00; INC-211 chờ người dùng xác nhận đã vào được tài khoản, Nam theo dõi lúc 15:00. Viết bàn giao cho ca sau. Chỉ liệt kê ticket còn mở, mỗi dòng gồm mã ticket, người phụ trách, giờ và việc tiếp theo. Sắp xếp theo giờ.",
  },
  {
    get label() { return tr("Ưu tiên xử lý sự cố", "Prioritise incidents"); },
    text: "Bạn là trưởng ca IT, chỉ có hai kỹ sư trực. VPN lỗi khiến 25 nhân viên từ xa không làm việc được. Cùng lúc, cổng thanh toán chập chờn, 15% giao dịch thất bại trong 10 phút. Ưu tiên một sự cố, phân công hai kỹ sư và nêu điều kiện đổi ưu tiên. Trả lời trong 3 gạch đầu dòng ngắn.",
  },
];

const msg = (e: unknown) => (e instanceof Error ? e.message : tr("Có lỗi xảy ra.", "Something went wrong."));

export default function PlaygroundPage() {
  return (
    <Suspense fallback={<p role="status" className="text-sm">{tr("Đang mở Playground…", "Opening Playground…")}</p>}>
      <Playground />
    </Suspense>
  );
}

function Playground() {
  const names = useDisplayNames();
  const requestedAppId = useSearchParams().get("application_id");
  const [apps, setApps] = useState<Application[] | null>(null);
  const [appLoadError, setAppLoadError] = useState("");
  const [prompt, setPrompt] = useState("");
  const [run, setRun] = useState<{ appId: string; completion: Completion } | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [modelRead, setModelRead] = useState<{ appId: string; items: string[]; error?: string } | null>(null);
  const [selection, setSelection] = useState<{ appId: string; id: string } | null>(null);
  const inFlight = useRef(false);

  useEffect(() => {
    let live = true;
    f02Api
      .listApps()
      .then((list) => {
        if (!live) return;
        setApps(list);
      })
      .catch((e) => {
        if (!live) return;
        setAppLoadError(msg(e));
      });
    return () => {
      live = false;
    };
  }, []);

  const app = requestedAppId === null
    ? apps?.find((item) => item.status === "active") ?? apps?.[0]
    : apps?.find((item) => item.id === requestedAppId);
  const invalidApp = apps !== null && requestedAppId !== null && !app;
  const activeAppId = app?.status === "active" ? app.id : undefined;
  useEffect(() => {
    if (!activeAppId) return;
    let live = true;
    f02Api.playgroundModels(activeAppId).then(({ items }) => {
      if (live) setModelRead({ appId: activeAppId, items });
    }).catch((err) => {
      if (live) setModelRead({ appId: activeAppId, items: [], error: msg(err) });
    });
    return () => { live = false; };
  }, [activeAppId]);

  const models = modelRead?.appId === activeAppId ? modelRead : null;
  const model = selection && selection.appId === activeAppId && models?.items.includes(selection.id)
    ? selection.id : "auto";
  const text = prompt.trim();
  const canSend = app?.status === "active" && text.length > 0 && text.length <= MAX_PROMPT && !loading;
  const result = run && run.appId === app?.id ? run.completion : null;

  function selectApp(appId: string) {
    const url = new URL(window.location.href);
    url.searchParams.set("application_id", appId);
    window.history.replaceState(null, "", url);
    setSelection(null);
    setModelRead(null);
    setRun(null);
    setError("");
  }

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!app || !canSend || inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    setError("");
    setRun(null);
    try {
      const completion = await f02Api.playground(app.id, [{ role: "user", content: text }], model);
      setRun({ appId: app.id, completion });
    } catch (err) {
      setError(msg(err));
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }

  const answer = result?.choices[0]?.message.content;
  const meta = result?.gateway_metadata ?? null;

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">API Playground</h1>
          <p className="text-sm text-[var(--muted)]">{tr("Gửi yêu cầu bằng danh tính ứng dụng của bạn.", "Send requests using your application's identity.")}</p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm">
            Application
            <select
              className={`${input} mt-1 min-w-48`}
              value={app?.id ?? ""}
              onChange={(e) => selectApp(e.target.value)}
              disabled={loading || !apps?.length}
              aria-describedby={invalidApp || app?.status === "disabled" ? "playground-app-status" : undefined}
            >
              <option value="" disabled>{apps === null && !appLoadError ? tr("Đang tải…", "Loading…") : tr("Chọn ứng dụng", "Choose an application")}</option>
              {(apps ?? []).map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                  {a.status !== "active" ? " (disabled)" : ""}
                </option>
              ))}
            </select>
          </label>
          <label className="min-w-0 max-w-full text-sm">
            Model
            <select
              className={`${input} mt-1 max-w-full min-w-48`}
              value={model}
              onChange={(event) => {
                if (activeAppId) setSelection({ appId: activeAppId, id: event.target.value });
                setRun(null);
                setError("");
              }}
              disabled={!activeAppId || loading || models === null}
              aria-describedby={activeAppId && models === null ? "playground-model-status" : undefined}
            >
              <option value="auto">Auto routing</option>
              {(models?.items ?? []).map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
            </select>
          </label>
        </div>
      </div>

      <ErrorNote message={appLoadError} />
      <ErrorNote message={models?.error ? tr(`Không tải được danh sách model. ${models.error}`, `Could not load the model list. ${models.error}`) : ""} />
      {activeAppId && models === null && (
        <p id="playground-model-status" className="text-sm text-[var(--muted)]" role="status">{tr("Đang tải model của ứng dụng…", "Loading the application's models…")}</p>
      )}
      {apps?.length === 0 && !invalidApp && (
        <Card>
          <p className="text-sm">{tr("Bạn chưa có application nào. Hãy tạo một application ở trang Applications & Keys trước.", "You have no applications yet. Create one on the Applications & Keys page first.")}</p>
        </Card>
      )}
      {(invalidApp || app?.status === "disabled") && (
        <p id="playground-app-status" role="status" className="rounded-md bg-[var(--review)] px-3 py-2 text-sm">
          {invalidApp
            ? tr("Không tìm thấy ứng dụng trong phạm vi bạn được cấp. Hãy chọn ứng dụng hợp lệ để gửi request.", "Application not found in your scope. Choose a valid application to send a request.")
            : tr("Ứng dụng này đã bị tắt. Hãy chọn ứng dụng đang hoạt động để gửi request.", "This application is disabled. Choose an active application to send a request.")}
        </p>
      )}

      <div className="grid gap-4 lg:grid-cols-[1fr_360px]">
        <Card className="space-y-3">
          <form onSubmit={send} className="space-y-3">
            <fieldset disabled={loading} className="min-w-0">
              <legend className="mb-2 text-sm font-medium">{tr("Prompt mẫu", "Sample prompts")}</legend>
              <div className="flex flex-wrap gap-2">
                {PROMPT_EXAMPLES.map((example) => (
                  <button
                    key={example.label}
                    type="button"
                    className={btnGhost}
                    onClick={() => setPrompt(example.text)}
                  >
                    {example.label}
                  </button>
                ))}
              </div>
            </fieldset>
            <label className="block text-sm font-medium">
              Prompt
              <textarea
                className={`${input} mt-1 min-h-32`}
                value={prompt}
                maxLength={MAX_PROMPT}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder={tr("Phân tích nguyên nhân lỗi 502 trong hệ microservices…", "Analyse the cause of 502 errors in a microservices system…")}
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
                    setRun(null);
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
              {loading ? tr("Đang chờ phản hồi…", "Waiting for a response…") : (answer ?? <span className="text-[var(--muted)]">{tr("Chưa có phản hồi.", "No response yet.")}</span>)}
            </div>
          </div>
        </Card>

        <div className="space-y-3">
          <RoutingDecisionPanel meta={loading ? null : meta} />
          {!loading && meta && (
            <Link className={`${btnGhost} block w-full text-center`} href={requestTraceHref(meta.request_id)}>
              View Trace
            </Link>
          )}
        </div>
      </div>
    </div>
  );
}
