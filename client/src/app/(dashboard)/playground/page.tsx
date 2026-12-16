"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";
import { RoutingDecisionPanel } from "@/components/RoutingDecisionPanel";
import { useDisplayNames } from "@/components/DisplayNames";
import { Icon } from "@/components/icons";
import { FallbackLine } from "@/components/FallbackNotice";
import { NoRouteNotice } from "@/components/NoRouteNotice";
import { ErrorNote, SegmentTabs, btnGhost, btnPrimary } from "@/components/ui";
import { routingReasonText } from "@/lib/routingReason";
import { formatCost, formatLatency } from "@/app/_observability/format";
import { f02Api } from "@/lib/f02Api";
import type { Application, ChatMessage, Completion, Integration, LevelChoice, RequestOptions, ToolCall } from "@/lib/f02Api";
import { EMPTY_SETTINGS, buildMessages, parseOptions, replyOf, toPython, waitingForTools } from "@/lib/playgroundRequest";
import type { OutputKind, RequestSettings } from "@/lib/playgroundRequest";
import { SCENARIOS, composePrompt, scenarioSettings } from "@/lib/playgroundScenarios";
import type { Scenario } from "@/lib/playgroundScenarios";
import { ROUTING_LEVELS, levelLabel } from "@/lib/routingLevels";
import type { RoutingLevel } from "@/lib/routingLevels";
import { requestTraceHref } from "@/lib/observability";
import { tr } from "@/lib/i18n";
import { readNoRoute } from "@/lib/noRoute";
import type { NoRouteDetails } from "@/lib/noRoute";

const MAX_PROMPT = 5000;

const SAMPLE_TOOLS = SCENARIOS.find((item) => item.tools)?.tools ?? "";

const msg = (e: unknown) => (e instanceof Error ? e.message : tr("Có lỗi xảy ra.", "Something went wrong."));

/** `sent` là message mới của lượt: một câu hỏi, hoặc các kết quả tool. `request` là đúng body đã gửi đi. */
type Turn = {
  id: number; appId: string; sent: ChatMessage[]; request: PlaygroundBody; completion?: Completion; error?: string; skipped?: boolean;
  documentPrompt?: { question: string; attachment: string };
  noRoute?: { requestId?: string; details: NoRouteDetails | null };
};

type PlaygroundBody = { model: string; messages: ChatMessage[] } & RequestOptions;

const selectClass = "h-[34px] max-w-full rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)]";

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
  const [attachment, setAttachment] = useState<string>();
  const [prompt, setPrompt] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [focused, setFocused] = useState<number | null>(null);
  const [loading, setLoading] = useState(false);
  const [tab, setTab] = useState<"request" | "routing" | "code">("request");
  const [settings, setSettings] = useState<RequestSettings>(EMPTY_SETTINGS);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const [modelRead, setModelRead] = useState<{ appId: string; items: string[]; error?: string } | null>(null);
  const [selection, setSelection] = useState<{ appId: string; id: string } | null>(null);
  const [level, setLevel] = useState<RoutingLevel | "">("");
  const [comparison, setComparison] = useState<{ items?: LevelChoice[]; error?: string } | null>(null);
  const [scenario, setScenario] = useState<Scenario | null>(null);
  const inFlight = useRef(false);
  const counter = useRef(0);
  const lastTurn = useRef<HTMLLIElement>(null);
  const lastAnswer = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    let live = true;
    f02Api.listApps().then((list) => { if (live) setApps(list); }).catch((e) => { if (live) setAppLoadError(msg(e)); });
    return () => { live = false; };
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

  useEffect(() => {
    if (!loading && lastAnswer.current) lastAnswer.current.scrollIntoView({ block: "start" });
    else lastTurn.current?.scrollIntoView({ block: "end" });
  }, [turns.length, loading]);

  const models = modelRead?.appId === activeAppId ? modelRead : null;
  const model = selection && selection.appId === activeAppId && models?.items.includes(selection.id) ? selection.id : "auto";
  const text = composePrompt(prompt, attachment);
  const visible = turns.filter((turn) => turn.appId === app?.id);
  const pending = waitingForTools(visible);
  const parsed = parseOptions(settings);
  const optionsInvalid = Boolean(parsed.toolsError || parsed.schemaError);
  const canSend = app?.status === "active" && prompt.trim().length > 0 && (attachment === undefined || !!attachment.trim()) && text.length <= MAX_PROMPT && !loading && !optionsInvalid && !pending;
  const shown = visible.find((turn) => turn.id === focused) ?? [...visible].reverse().find((turn) => turn.completion);
  const meta = shown?.completion?.gateway_metadata ?? null;
  // Router IRT không phân loại dễ/khó: độ tin cậy là xác suất model thực thi trả lời đúng.
  const decision = meta?.routing_decision;
  const confidence = meta?.classification_confidence
    ?? (decision?.strategy.startsWith("irt_router") ? decision.decision.candidate_probabilities[meta?.actual_model ?? ""] : null);
  const sessionCost = visible.reduce((sum, turn) => sum + Number(turn.completion?.gateway_metadata.estimated_cost_usd ?? 0), 0);

  function selectApp(appId: string) {
    const url = new URL(window.location.href);
    url.searchParams.set("application_id", appId);
    window.history.replaceState(null, "", url);
    setSelection(null);
    setModelRead(null);
    setFocused(null);
    setComparison(null);
  }

  /** Phiên mới: bỏ hội thoại và mọi cài đặt của app này để request sau không dính request trước. */
  function reset(next: Scenario | null) {
    setTurns((list) => list.filter((turn) => turn.appId !== app?.id));
    setFocused(null);
    setComparison(null);
    setScenario(next);
    setAttachment(next?.attachment);
    setPrompt(next?.prompt ?? "");
    setSettings(next ? scenarioSettings(next) : EMPTY_SETTINGS);
    setTab("request");
  }

  async function compareLevels() {
    if (!app || !canSend) return;
    setComparison({});
    try {
      const { items } = await f02Api.playgroundLevels(app.id, buildMessages(visible, [{ role: "user", content: text }], settings), parsed.options);
      setComparison({ items });
    } catch (err) {
      setComparison({ error: msg(err) });
    }
  }

  async function send(event?: FormEvent) {
    event?.preventDefault();
    if (!canSend) return;
    if (await dispatch([{ role: "user", content: text }])) setTab("routing");
  }

  async function dispatch(sent: ChatMessage[]): Promise<boolean> {
    if (!app || inFlight.current || optionsInvalid) return false;
    inFlight.current = true;
    const id = ++counter.current;
    const messages = buildMessages(visible, sent, settings);
    const documentPrompt = sent[0].role === "user" && attachment ? { question: prompt.trim(), attachment } : undefined;
    setTurns((list) => [...list, { id, appId: app.id, sent, documentPrompt, request: { model, messages, ...parsed.options } }]);
    setFocused(id);
    if (sent[0].role === "user") {
      setPrompt("");
      setAttachment(undefined);
    }
    setComparison(null);
    setLoading(true);
    try {
      const completion = await f02Api.playground(app.id, messages, model, parsed.options, model === "auto" && level ? level : undefined);
      setTurns((list) => list.map((turn) => (turn.id === id ? { ...turn, completion } : turn)));
      return true;
    } catch (err) {
      setTurns((list) => list.map((turn) => (turn.id === id ? { ...turn, error: msg(err), noRoute: readNoRoute(err) ?? undefined } : turn)));
      return false;
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }

  function onKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void send();
    }
  }

  return (
    <div className="grid gap-4 lg:h-[calc(100dvh-6.25rem)] lg:grid-cols-[minmax(0,1fr)_390px]">
      <section aria-labelledby="playground-title" className="flex min-h-[32rem] min-w-0 flex-col overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)] shadow-[var(--shadow-xs)]">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--line)] px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <h1 id="playground-title" className="sr-only">API Playground</h1>
            <label className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
              <span>App</span>
              <select className={selectClass} value={app?.id ?? ""} onChange={(e) => selectApp(e.target.value)} disabled={loading || !apps?.length}
                aria-describedby={invalidApp || app?.status === "disabled" ? "playground-app-status" : undefined}>
                <option value="" disabled>{apps === null && !appLoadError ? tr("Đang tải…", "Loading…") : tr("Chọn ứng dụng", "Choose an application")}</option>
                {(apps ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}{a.status !== "active" ? " (disabled)" : ""}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
              <span>Model</span>
              <select className={selectClass} value={model} disabled={!activeAppId || loading || models === null}
                onChange={(event) => { if (activeAppId) setSelection({ appId: activeAppId, id: event.target.value }); }}>
                <option value="auto">{tr("Tự định tuyến (auto)", "Auto routing")}</option>
                {(models?.items ?? []).map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
              </select>
            </label>
            {model === "auto" && (
              <label className="flex items-center gap-1.5 text-xs text-[var(--muted)]">
                <span>{tr("Mức độ", "Level")}</span>
                <select className={selectClass} value={level} disabled={!activeAppId || loading} onChange={(event) => setLevel(event.target.value as RoutingLevel | "")}>
                  <option value="">{tr("Theo policy của app", "App policy")}</option>
                  {ROUTING_LEVELS.map((id) => <option key={id} value={id}>{levelLabel(id)}</option>)}
                </select>
              </label>
            )}
            {activeAppId && models === null && <span role="status" className="text-xs text-[var(--muted)]">{tr("Đang tải model…", "Loading models…")}</span>}
            {models?.error && <span role="alert" className="text-xs text-[var(--error)]">{tr("Không tải được danh sách model.", "Could not load the model list.")}</span>}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded-full bg-[var(--neutral-bg)] px-2.5 py-1 text-xs font-medium text-[var(--muted)] tabular-nums">
              {visible.length} {tr("lượt gửi", "requests")}
              {visible.length > 0 && ` · ${formatCost(String(sessionCost))}`}
            </span>
            <button type="button" className={`${btnGhost} h-8 text-xs lg:hidden`} onClick={() => setInspectorOpen(true)}>{tr("Chi tiết", "Details")}</button>
            <button type="button" className={`${btnGhost} h-8 text-xs`} disabled={loading}
              onClick={() => reset(null)}>
              {tr("Phiên mới", "New session")}
            </button>
          </div>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-5" aria-live="polite">
          <ErrorNote message={appLoadError} />
          {apps?.length === 0 && (
            <div role="status" className="mx-auto mb-4 flex max-w-xl items-center justify-between gap-3 rounded-lg border border-[var(--line)] bg-[var(--canvas)] px-3 py-2 text-xs text-[var(--muted)]">
              <span className="flex items-center gap-2"><Icon name="apps" className="h-4 w-4" />{tr("Chưa có ứng dụng để gửi thử.", "No application to test with yet.")}</span>
              <Link className="font-medium text-[var(--brand)] hover:underline" href="/applications">{tr("Tạo ứng dụng →", "Create one →")}</Link>
            </div>
          )}
          {(invalidApp || app?.status === "disabled") && (
            <p id="playground-app-status" role="status" className="rounded-md bg-[var(--review)] px-3 py-2 text-sm">
              {invalidApp
                ? tr("Không tìm thấy ứng dụng trong phạm vi bạn được cấp. Hãy chọn ứng dụng hợp lệ để gửi request.", "Application not found in your scope. Choose a valid application to send a request.")
                : tr("Ứng dụng này đã bị tắt. Hãy chọn ứng dụng đang hoạt động để gửi request.", "This application is disabled. Choose an active application to send a request.")}
            </p>
          )}

          {visible.length === 0 ? (
            <div className="mx-auto flex min-h-full max-w-3xl flex-col items-center justify-center gap-3 text-center">
              <span className="grid h-11 w-11 place-items-center rounded-xl bg-[var(--brand-soft)] text-[var(--brand)]"><Icon name="playground" className="h-5 w-5" /></span>
              <h2 className="font-semibold">{tr("Thử nghiệm định tuyến Gateway", "Try Gateway routing")}</h2>
              <p className="max-w-md text-xs text-[var(--muted)]">
                {tr("Chọn một kịch bản bên dưới rồi bấm Gửi. Mỗi câu hỏi mới được chọn model lại; gửi kết quả tool thì giữ nguyên model.", "Pick a scenario below and press Send. Each new question is routed again; tool results stay on the same model.")}
              </p>
              <div className="mt-2 grid w-full gap-2 text-left sm:grid-cols-2">
                {SCENARIOS.map((item) => (
                  <button key={item.id} type="button" disabled={loading} aria-pressed={scenario?.id === item.id} onClick={() => reset(item)}
                    className={`rounded-xl border px-3.5 py-2.5 text-left transition hover:border-[var(--brand)] ${scenario?.id === item.id ? "border-[var(--brand)] bg-[var(--brand-soft)]" : "border-[var(--line)]"}`}>
                    <span className="flex items-center justify-between gap-2 text-sm font-medium">
                      {item.label}
                      {item.tools && <span className="rounded-full bg-[var(--neutral-bg)] px-2 text-[11px] font-normal text-[var(--muted)]">{tr("có tool", "uses tools")}</span>}
                    </span>
                    <span className="mt-0.5 line-clamp-2 block text-xs text-[var(--muted)]">{item.prompt.split("\n").at(-1)}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <ol className="mx-auto flex max-w-3xl flex-col gap-5">
              {visible.map((turn) => {
                const reply = replyOf(turn);
                const question = turn.sent[0].role === "user" ? turn.sent[0].content : null;
                const turnMeta = turn.completion?.gateway_metadata;
                const reason = turnMeta && routingReasonText({
                  routing_reason: turnMeta.routing_reason ?? null,
                  routing_decision: turnMeta.routing_decision,
                }, names.model);
                const selected = turn === shown;
                return (
                  <li key={turn.id} ref={turn === visible.at(-1) ? lastTurn : null} className="space-y-2 [overflow-wrap:anywhere]">
                    {question !== null
                      ? <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-[var(--soft)] px-4 py-2.5 text-sm">
                          {turn.documentPrompt && <DocumentPanel value={turn.documentPrompt.attachment} />}
                          <p className="whitespace-pre-wrap">{turn.documentPrompt?.question ?? question}</p>
                        </div>
                      : turn.sent.map((message) => (
                        <div key={message.tool_call_id} className="ml-auto max-w-[85%] rounded-2xl rounded-br-sm bg-[var(--soft)] px-4 py-2.5 text-sm">
                          <p className="mb-1 text-xs text-[var(--muted)]">{tr("Kết quả tool", "Tool result")}</p>
                          <pre className="whitespace-pre-wrap font-mono text-xs [overflow-wrap:anywhere]">{message.content}</pre>
                        </div>
                      ))}
                    <RequestSummary request={turn.request} />
                    {turn.noRoute ? <NoRouteNotice details={turn.noRoute.details} requestId={turn.noRoute.requestId} renderModel={names.model} /> : turn.error ? <ErrorNote message={turn.error} /> : !turn.completion ? (
                      <p className="text-sm text-[var(--muted)]" role="status">{tr("Đang chờ phản hồi…", "Waiting for a response…")}</p>
                    ) : (
                      <button type="button" ref={turn === visible.at(-1) ? lastAnswer : null} onClick={() => { setFocused(turn.id); setTab("routing"); }} aria-pressed={selected}
                        className={`block w-full scroll-mt-16 rounded-2xl rounded-bl-sm border px-4 py-3 text-left text-sm ${selected ? "border-[var(--brand)]" : "border-[var(--line)] hover:border-[var(--muted)]"}`}>
                        {turnMeta && (
                          <span className="mb-2 flex min-w-0 flex-wrap [overflow-wrap:anywhere] gap-x-3 gap-y-1 text-xs text-[var(--muted)]">
                            <span className="font-medium text-[var(--ink)]">{names.model(turnMeta.actual_model ?? "") || "—"}</span>
                            <RoutingKind source={turnMeta.routing_decision?.decision.source} />
                            <span>{formatCost(turnMeta.estimated_cost_usd)}</span>
                            {turnMeta.latency_ms != null && <span>{formatLatency(turnMeta.latency_ms)}</span>}
                            {turn.completion?.usage && <span>{turn.completion.usage.total_tokens} tokens</span>}
                            {turnMeta.fallback_used && <span className="text-[var(--warning)]">{tr("Dự phòng", "Fallback")}</span>}
                            {reason && <span className="line-clamp-2 basis-full" title={reason}>{reason}</span>}
                          </span>
                        )}
                        {(reply?.content || !reply?.tool_calls?.length) && <span className="block whitespace-pre-wrap">{reply?.content || "—"}</span>}
                        {reply?.tool_calls?.map((call) => <ToolCallView key={call.id} call={call} />)}
                      </button>
                    )}
                    {turn === pending && (
                      <ToolResultForm key={turn.id} calls={reply?.tool_calls ?? []} samples={scenario?.results} disabled={loading || optionsInvalid || app?.status !== "active"}
                        onSubmit={(results) => void dispatch(results)}
                        onSkip={() => setTurns((list) => list.map((item) => (item.id === turn.id ? { ...item, skipped: true } : item)))} />
                    )}
                    {turn.skipped && <p className="text-xs text-[var(--muted)]">{tr("Đã bỏ qua, không gửi lượt này ở câu sau.", "Skipped; not sent with later requests.")}</p>}
                    {turnMeta?.fallback_used && (
                      <FallbackLine
                        calls={turnMeta.call_costs?.generation} preferredModel={turnMeta.selected_model}
                        actualModel={turnMeta.actual_model} renderModel={names.model}
                      />
                    )}
                  </li>
                );
              })}
            </ol>
          )}
        </div>

        {visible.length > 0 && (
          <div className="mx-3 mb-2 flex flex-wrap items-center gap-2" role="group" aria-label={tr("Kịch bản doanh nghiệp", "Business scenarios")}>
            {SCENARIOS.map((item) => (
              <button key={item.id} type="button" disabled={loading} aria-pressed={scenario?.id === item.id} title={item.prompt} onClick={() => reset(item)}
                className={`rounded-full border px-3 py-1.5 text-xs transition hover:border-[var(--brand)] hover:text-[var(--brand)] ${scenario?.id === item.id ? "border-[var(--brand)] text-[var(--brand)]" : "border-[var(--line)] text-[var(--muted)]"}`}>
                {item.label}
              </button>
            ))}
          </div>
        )}
        {comparison && <LevelComparison state={comparison} level={level} renderModel={names.model} onPick={setLevel} onClose={() => setComparison(null)} />}
        <form onSubmit={send} className="border-t border-[var(--line)] bg-[var(--surface-subtle)] p-3">
          <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-2.5 focus-within:border-[var(--brand)]">
            {attachment !== undefined && (
              <DocumentPanel key={scenario?.id} value={attachment} onChange={(value) => { setAttachment(value); setComparison(null); }} />
            )}
            <label className="sr-only" htmlFor="playground-prompt">Prompt</label>
            <textarea id="playground-prompt" value={prompt} maxLength={MAX_PROMPT} rows={2} onChange={(e) => { setPrompt(e.target.value); setComparison(null); }} onKeyDown={onKey}
              placeholder={tr("Nhập prompt để kiểm thử định tuyến và Guardrails…", "Type a prompt to test routing and Guardrails…")}
              className="block w-full resize-none bg-transparent px-1 py-1 text-sm text-[var(--ink)] outline-none!" />
            <div className="flex items-center justify-between pt-1.5">
              <span className="text-[11px] text-[var(--muted)]">
                {pending ? tr("Nhập kết quả tool ở trên để model trả lời tiếp.", "Enter the tool result above to continue.")
                  : optionsInvalid ? <span className="text-[var(--error)]">{tr("Cài đặt request chưa hợp lệ.", "Request settings are invalid.")}</span>
                    : <><span className={text.length > MAX_PROMPT ? "text-[var(--error)]" : undefined}>{text.length}/{MAX_PROMPT}{attachment !== undefined && tr(" gồm tài liệu", " incl. document")}</span> · Enter {tr("để gửi", "to send")}</>}
              </span>
              <span className="flex items-center gap-2">
                {model === "auto" && (
                  <button type="button" className={`${btnGhost} h-8 text-xs`} disabled={!canSend} onClick={() => void compareLevels()}
                    title={tr("Chỉ hỏi router, không gọi model", "Asks the router only; no model call")}>
                    {tr("So sánh 5 mức", "Compare 5 levels")}
                  </button>
                )}
                <button type="submit" disabled={!canSend}
                  className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg bg-[var(--brand)] px-3.5 text-xs font-semibold text-[var(--on-brand)] transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40">
                  {loading ? tr("Đang gửi…", "Sending…") : tr("Gửi", "Send")} <span aria-hidden="true">↑</span>
                </button>
              </span>
            </div>
          </div>
        </form>
      </section>

      {inspectorOpen && <button type="button" aria-label={tr("Đóng chi tiết", "Close details")} className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setInspectorOpen(false)} />}
      <aside className={`${inspectorOpen ? "fixed inset-y-0 right-0 z-40 flex w-[min(400px,92vw)]" : "hidden"} min-h-0 flex-col overflow-hidden border border-[var(--line)] bg-[var(--surface)] lg:static lg:z-auto lg:flex lg:w-auto lg:rounded-xl`}>
        <div role="tablist" aria-label={tr("Chi tiết", "Details")} className="m-3 grid grid-cols-3 rounded-lg bg-[var(--soft)] p-1 text-sm">
          {(["request", "routing", "code"] as const).map((key) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={`min-h-9 rounded-md ${tab === key ? "bg-[var(--surface)] font-semibold shadow-sm" : "text-[var(--muted)]"}`}>
              {key === "request" ? "Request" : key === "routing" ? "Routing" : "Code"}
            </button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4" role="tabpanel">
          {tab === "request" ? (
            <>
              {(attachment !== undefined || shown?.documentPrompt) && (
                <details className="mb-3 rounded-lg border border-[var(--line)] p-3 text-xs">
                  <summary className="cursor-pointer font-medium">{attachment !== undefined ? tr("Prompt đầy đủ", "Full prompt") : tr("Prompt đã gửi", "Sent prompt")}</summary>
                  <pre className="mt-2 whitespace-pre-wrap [overflow-wrap:anywhere]">{attachment !== undefined ? text : shown?.sent[0].content}</pre>
                </details>
              )}
              <RequestSettingsForm value={settings} onChange={setSettings} toolsError={parsed.toolsError} schemaError={parsed.schemaError} />
            </>
          ) : tab === "routing" ? (
            <div className="space-y-3">
              {meta && (
                <dl className="grid grid-cols-3 gap-2 text-center">
                  {[[tr("Chi phí", "Cost"), formatCost(meta.estimated_cost_usd).replace(/\s/g, " ")], [tr("Độ trễ", "Latency"), meta.latency_ms == null ? "—" : formatLatency(meta.latency_ms)],
                    [tr("Độ tin cậy", "Confidence"), confidence == null ? "—" : `${Math.round(confidence * 100)}%`]].map(([label, value]) => (
                    <div key={label} className="min-w-0 rounded-lg border border-[var(--line)] bg-[var(--canvas)] px-2 py-2.5">
                      <dt className="text-[11px] uppercase tracking-wide text-[var(--muted)]">{label}</dt>
                      <dd className="mt-0.5 [overflow-wrap:anywhere] text-sm font-semibold">{value}</dd>
                    </div>
                  ))}
                </dl>
              )}
              <RoutingDecisionPanel meta={meta} framed={false} />
              {meta && <button type="button" className={`${btnGhost} w-full`} onClick={() => void navigator.clipboard?.writeText(meta.request_id)}>{tr("Sao chép Request ID", "Copy Request ID")}</button>}
              {meta && <Link className={`${btnGhost} w-full`} href={requestTraceHref(meta.request_id)}>{tr("Xem trace đầy đủ", "View full trace")}</Link>}
            </div>
          ) : <CodeSample appId={activeAppId} body={shown?.request ?? {
            model, messages: buildMessages([], [{ role: "user", content: text || "Xin chào" }], settings), ...parsed.options,
          }} />}
        </div>
      </aside>
    </div>
  );
}

function ToolCallView({ call }: { call: ToolCall }) {
  let text = call.function.arguments;
  try {
    text = JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    /* Model trả đối số không phải JSON: hiện nguyên văn. */
  }
  return (
    <span className="mt-2 block rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
      <span className="block text-xs text-[var(--muted)]">{tr("Model muốn gọi tool", "The model wants to call")} <b className="font-mono text-[var(--ink)]">{call.function.name}</b></span>
      <span className="mt-1 block whitespace-pre-wrap font-mono text-xs">{text}</span>
    </span>
  );
}

/** Lượt này router chọn model mới, hay giữ model vì đang dở vòng gọi tool. */
function RoutingKind({ source }: { source?: string }) {
  if (source !== "irt_router" && source !== "tool_loop") return null;
  const kept = source === "tool_loop";
  return (
    <span className={`rounded-full px-2 ${kept ? "bg-[var(--neutral-bg)] text-[var(--muted)]" : "bg-[var(--brand-soft)] text-[var(--brand)]"}`}>
      {kept ? tr("Giữ model", "Model kept") : tr("Chọn model mới", "Newly routed")}
    </span>
  );
}

/** Toàn bộ những gì lượt này gửi lên Gateway: mỗi lượt là một request độc lập. */
function RequestSummary({ request }: { request: PlaygroundBody }) {
  const system = request.messages.find((message) => message.role === "system")?.content;
  const format = request.response_format?.type;
  const tools = (request.tools ?? []).map((tool) => tool.function.name);
  const rows: [string, string][] = [
    ["System prompt", system || tr("không có", "none")],
    [tr("Nội dung", "Messages"), request.messages.filter((message) => message.role !== "system")
      .map((message) => `${message.role}: ${message.content ?? (message.tool_calls ?? []).map((call) => `${call.function.name}(${call.function.arguments})`).join(", ")}`).join("\n")],
    ["Tools", tools.join(", ") || tr("không có", "none")],
    [tr("Định dạng", "Format"), format === "json_schema" ? tr("JSON theo schema", "JSON with a schema") : format === "json_object" ? "JSON" : tr("Văn bản", "Text")],
  ];
  return (
    <details className="ml-auto max-w-[85%] text-xs text-[var(--muted)]">
      <summary className="cursor-pointer text-right">
        {tr("Request đã gửi", "Request sent")}: {request.messages.length} message · {tools.length} tool · {rows[3][1]}
      </summary>
      <dl className="mt-1 space-y-2 rounded-lg border border-[var(--line)] bg-[var(--canvas)] p-3">
        {rows.map(([label, value]) => (
          <div key={label}><dt className="font-medium text-[var(--ink)]">{label}</dt><dd className="whitespace-pre-wrap">{value}</dd></div>
        ))}
      </dl>
    </details>
  );
}

function LevelComparison({ state, level, renderModel, onPick, onClose }: {
  state: { items?: LevelChoice[]; error?: string }; level: string; renderModel: (id: string) => string;
  onPick: (level: RoutingLevel) => void; onClose: () => void;
}) {
  return (
    <section aria-label={tr("So sánh 5 mức", "Compare 5 levels")} className="mx-3 mb-2 rounded-xl border border-[var(--line)] bg-[var(--canvas)] p-3 text-xs">
      <div className="mb-2 flex items-center justify-between gap-2">
        <p className="text-[var(--muted)]">{tr("Router sẽ chọn gì cho request này ở từng mức. Chưa gọi model nên không tốn tiền.", "What the router would choose at each level. No model is called, so this is free.")}</p>
        <button type="button" className={`${btnGhost} h-7 text-xs`} onClick={onClose}>{tr("Đóng", "Close")}</button>
      </div>
      {state.error ? <ErrorNote message={state.error} /> : !state.items ? <p role="status">{tr("Đang hỏi router…", "Asking the router…")}</p> : (
        <table className="w-full text-left">
          <thead className="text-[var(--muted)]"><tr>
            <th className="py-1 font-medium">{tr("Mức độ", "Level")}</th><th className="font-medium">Model</th>
            <th className="text-right font-medium">{tr("Chi phí ước tính", "Estimated cost")}</th><th />
          </tr></thead>
          <tbody>
            {state.items.map((item) => (
              <tr key={item.level} className="border-t border-[var(--line)]">
                <td className="py-1.5 font-medium">{levelLabel(item.level)}</td>
                <td>{renderModel(item.model)}</td>
                <td className="text-right tabular-nums">{formatCost(item.estimated_cost_usd)}</td>
                <td className="pl-3 text-right">
                  {item.level === level
                    ? <span className="text-[var(--brand)]">{tr("Đang chọn", "Selected")}</span>
                    : <button type="button" className="text-[var(--brand)] hover:underline" onClick={() => onPick(item.level)}>{tr("Chọn", "Select")}</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  );
}

/** Playground không chạy tool: người dùng nhập kết quả mà ứng dụng thật sẽ trả về. */
function ToolResultForm({ calls, samples, disabled, onSubmit, onSkip }: {
  calls: ToolCall[]; samples?: Record<string, string>; disabled: boolean; onSubmit: (results: ChatMessage[]) => void; onSkip: () => void;
}) {
  const [values, setValues] = useState<Record<string, string>>(
    () => Object.fromEntries(calls.map((call) => [call.id, samples?.[call.function.name] ?? ""])),
  );
  const ready = calls.every((call) => values[call.id]?.trim());
  return (
    <form className="space-y-2 rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && !disabled) onSubmit(calls.map((call) => ({ role: "tool", tool_call_id: call.id, content: values[call.id] })));
      }}>
      {calls.map((call) => (
        <label key={call.id} className="block text-xs text-[var(--muted)]">
          {tr("Kết quả của", "Result of")} <b className="font-mono text-[var(--ink)]">{call.function.name}</b>
          <textarea rows={3} value={values[call.id] ?? ""} onChange={(event) => setValues({ ...values, [call.id]: event.target.value })}
            placeholder='{"trang_thai": "đang giao", "du_kien": "16/12"}' className={fieldClass} />
        </label>
      ))}
      <div className="flex justify-end gap-2">
        <button type="button" className={`${btnGhost} h-8 text-xs`} disabled={disabled} onClick={onSkip}>{tr("Bỏ qua", "Skip")}</button>
        <button type="submit" className={`${btnPrimary} h-8 text-xs`} disabled={disabled || !ready}>{tr("Gửi kết quả", "Send result")}</button>
      </div>
    </form>
  );
}

const fieldClass = "mt-1 block w-full resize-y rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 py-2 font-mono text-xs text-[var(--ink)] outline-none focus:border-[var(--brand)]";

function RequestSettingsForm({ value, onChange, toolsError, schemaError }: {
  value: RequestSettings; onChange: (value: RequestSettings) => void; toolsError?: "json" | "shape"; schemaError?: "json" | "shape";
}) {
  const set = (change: Partial<RequestSettings>) => onChange({ ...value, ...change });
  return (
    <div className="space-y-4 text-sm">
      <label className="block">
        <span className="font-medium">System prompt</span>
        <textarea rows={4} value={value.system} onChange={(event) => set({ system: event.target.value })}
          placeholder={tr("Vai trò và quy tắc cho model (không bắt buộc)", "Role and rules for the model (optional)")}
          className={fieldClass.replace("font-mono ", "")} />
      </label>
      <label className="flex items-start gap-2">
        <input type="checkbox" className="mt-0.5" checked={value.remember} onChange={(event) => set({ remember: event.target.checked })} />
        <span>{tr("Nhớ hội thoại", "Keep the conversation")}<span className="block text-xs text-[var(--muted)]">{tr("Gửi kèm các lượt trước trong phiên này.", "Send earlier turns of this session too.")}</span></span>
      </label>
      <div>
        <label className="block">
          <span className="font-medium">Tools (JSON)</span>
          <textarea rows={9} spellCheck={false} value={value.tools} onChange={(event) => set({ tools: event.target.value })}
            aria-invalid={Boolean(toolsError)} placeholder='[{"type": "function", "function": {"name": "…"}}]' className={fieldClass} />
        </label>
        {toolsError && <p role="alert" className="mt-1 text-xs text-[var(--error)]">{toolsError === "json" ? tr("Không phải JSON hợp lệ.", "Not valid JSON.") : tr("Cần một mảng tool kiểu OpenAI.", "Expected an OpenAI-style tool array.")}</p>}
        {!value.tools.trim() && <button type="button" className={`${btnGhost} mt-2 h-8 text-xs`} onClick={() => set({ tools: SAMPLE_TOOLS })}>{tr("Dùng tool mẫu", "Use the sample tool")}</button>}
      </div>
      <label className="block">
        <span className="font-medium">{tr("Định dạng trả lời", "Response format")}</span>
        <select className={`${selectClass} mt-1 block w-full`} value={value.output} onChange={(event) => set({ output: event.target.value as OutputKind })}>
          <option value="text">{tr("Văn bản", "Text")}</option>
          <option value="json_object">JSON</option>
          <option value="json_schema">{tr("JSON theo schema", "JSON with a schema")}</option>
        </select>
      </label>
      {value.output === "json_schema" && (
        <label className="block">
          <span className="font-medium">JSON schema</span>
          <textarea rows={6} spellCheck={false} value={value.schema} onChange={(event) => set({ schema: event.target.value })}
            aria-invalid={Boolean(schemaError)} placeholder='{"type": "object", "properties": {}}' className={fieldClass} />
          {schemaError && <span role="alert" className="mt-1 block text-xs text-[var(--error)]">{tr("Cần một JSON schema dạng object.", "Expected a JSON schema object.")}</span>}
        </label>
      )}
    </div>
  );
}

/** Đoạn cURL để gọi Gateway bằng chính app và model đang chọn. Key thật không bao giờ hiện ở đây. */
function CodeSample({ appId, body }: { appId?: string; body: PlaygroundBody }) {
  const [language, setLanguage] = useState<"curl" | "python" | "javascript">("curl");
  const [info, setInfo] = useState<{ appId: string; data?: Integration; error?: string }>();
  useEffect(() => {
    if (!appId) return;
    let live = true;
    f02Api.integration(appId).then((data) => { if (live) setInfo({ appId, data }); }).catch((e) => { if (live) setInfo({ appId, error: msg(e) }); });
    return () => { live = false; };
  }, [appId]);
  const current = info?.appId === appId ? info : undefined;
  if (!appId) return <p className="text-sm text-[var(--muted)]">{tr("Chọn một ứng dụng đang hoạt động để xem mã mẫu.", "Choose an active application to see sample code.")}</p>;
  if (!current) return <p className="text-sm text-[var(--muted)]" role="status">{tr("Đang tải…", "Loading…")}</p>;
  if (current.error || !current.data) return <ErrorNote message={current.error ?? ""} />;
  const endpoint = current.data.gateway_endpoint;
  const key = current.data.sample_key;
  const json = JSON.stringify(body, null, 2);
  const fields = Object.entries(body);
  const base = endpoint.replace(/\/chat\/completions$/, "");
  const snippets = {
    curl: `curl -X POST ${endpoint} \\\n  -H "Authorization: Bearer ${key}" \\\n  -H "Content-Type: application/json" \\\n  -d '${json.replace(/'/g, "'\\''")}'`,
    python: `from openai import OpenAI\n\nclient = OpenAI(base_url="${base}", api_key="${key}")\nresponse = client.chat.completions.create(\n${fields.map(([name, value]) => `${name}=${toPython(value, 1)},`).join("\n    ")}\n)\nprint(response.choices[0].message)`,
    javascript: `import OpenAI from "openai";\n\nconst client = new OpenAI({ baseURL: "${base}", apiKey: "${key}" });\nconst response = await client.chat.completions.create(${json});\nconsole.log(response.choices[0].message);`,
  } as const;
  const code = snippets[language];
  return (
    <div className="space-y-3 text-sm">
      <SegmentTabs label="Code" value={language} onChange={setLanguage} options={[
        { id: "curl", label: "cURL" }, { id: "python", label: "Python" }, { id: "javascript", label: "JavaScript" },
      ]} />
      <p className="text-xs text-[var(--muted)]">{tr("Thay key mẫu bằng Gateway key của ứng dụng. Key đầy đủ chỉ hiện một lần khi tạo.", "Replace the sample key with your application's Gateway key. The full key is shown only once when created.")}</p>
      <pre className="overflow-x-auto rounded-lg bg-[var(--canvas)] p-3 text-xs leading-5"><code>{code}</code></pre>
      <button type="button" className={`${btnGhost} w-full`} onClick={() => void navigator.clipboard?.writeText(code)}>{tr("Sao chép", "Copy")}</button>
    </div>
  );
}

function DocumentPanel({ value, onChange }: { value: string; onChange?: (value: string) => void }) {
  const title = tr("Tài liệu đính kèm", "Attached document");
  return (
    <details className="group mb-2 rounded-lg border border-[var(--line)] bg-[var(--canvas)] text-xs">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" className="size-4 shrink-0 text-[var(--brand)]">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M8 12h8M8 16h6" />
        </svg>
        <span className="shrink-0 font-medium">{title}</span>
        <span className="truncate text-[var(--muted)]">{value.split("\n")[0] || tr("Nhập tài liệu", "Enter document")}</span>
        <span aria-hidden="true" className="ml-auto text-[var(--muted)] group-open:rotate-180">⌄</span>
      </summary>
      {onChange ? (
        <textarea aria-label={title} className="block max-h-32 w-full rounded-b-lg border-t border-[var(--line)] bg-[var(--surface)] p-3 leading-5" rows={5}
          value={value} maxLength={MAX_PROMPT} onChange={(event) => onChange(event.target.value)} />
      ) : <p className="whitespace-pre-wrap px-3 pb-3 leading-5">{value}</p>}
    </details>
  );
}
