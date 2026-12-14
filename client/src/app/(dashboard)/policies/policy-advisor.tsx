"use client";

import { tr } from "@/lib/i18n";
import { formatLatency } from "@/app/_observability/format";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApplicationName, ModelName } from "@/components/DisplayNames";
import { SettingSwitch } from "@/components/SettingSwitch";
import { Card, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { chatOutcomeBadge, policyVersionHref, routingWeights } from "@/lib/advisor-chat";
import type { Application } from "@/lib/f02Api";
import { newIdempotencyKey } from "@/lib/evaluations";
import { messageOf, type PolicyInput, type PolicyVersion, type RoutingStrategy } from "@/lib/f03Api";
import { requestTraceHref } from "@/lib/observability";
import { advisorApi, type ChatEntry, type Decision, type Preferences, type Proposal, type ProposalValue } from "@/lib/policy-optimization";
import { RoutingExperiments } from "./routing-experiments";

const starter = () => [tr("Tối ưu policy hiện tại cho tôi", "Optimize my current policy"), tr("Đề xuất policy đầu tiên cho ứng dụng này", "Suggest an initial policy for this application")];
function proposalStatus() {
  return {
    pending_review: tr("Chờ duyệt", "Pending review"),
    draft_created: tr("Đã tạo bản nháp", "Draft created"),
    dismissed: tr("Đã bỏ qua", "Dismissed"),
    stale: tr("Đã cũ", "Outdated"),
  };
}
function strategyLabels(): Record<RoutingStrategy, string> {
  return {
    balanced: tr("Cân bằng", "Balanced"), cost_optimized: tr("Ưu tiên chi phí", "Prioritize cost"), latency_optimized: tr("Ưu tiên độ trễ", "Prioritize latency"),
    quality_optimized: tr("Ưu tiên chất lượng", "Prioritize quality"), custom: tr("Tùy chỉnh", "Custom"),
  };
}
function signalLabels() {
  return {
    fallback: tr("Lỗi chưa phục hồi", "Unrecovered errors"), latency: tr("Độ trễ", "Latency"), cost: tr("Chi phí", "Cost"), reliability: tr("Tỷ lệ lỗi", "Error rate"),
  };
}
function changeLabels(): Record<string, string> {
  return {
    application_id: tr("Phạm vi áp dụng", "Scope"),
    "smart_routing.strategy": tr("Chiến lược", "Strategy"),
    "smart_routing.suitability_weight": tr("Trọng số phù hợp", "Suitability weight"),
    "smart_routing.cost_weight": tr("Trọng số chi phí", "Cost weight"),
    "smart_routing.latency_weight": tr("Trọng số độ trễ", "Latency weight"),
    "smart_routing.allowed_model_ids": tr("Model được phép", "Allowed models"),
    "smart_routing.allowed_provider_ids": tr("Nhà cung cấp được phép", "Allowed providers"),
    "smart_routing.explicit_fallback_models": tr("Model dự phòng ưu tiên", "Preferred fallback models"),
    "smart_routing.max_estimated_cost_usd": tr("Trần ước tính (USD/request)", "Estimated limit (USD/request)"),
    "smart_routing.min_selection_probability": tr("Xác suất chọn tối thiểu", "Minimum selection probability"),
    "constraints.max_cost_per_request_usd": tr("Trần chi phí (USD/request)", "Cost limit (USD/request)"),
    "constraints.max_latency_ms": tr("Trần độ trễ (ms)", "Latency limit (ms)"),
    "constraints.quality_floor": tr("Điểm chất lượng tối thiểu", "Minimum quality score"),
  };
}
function preferenceLabels(): Record<string, string> {
  return {
    policy_cost_limit_not_enforced: tr("Chưa áp dụng trần chi phí yêu cầu.", "The requested cost limit is not enforced."),
    latency_unverified_or_exceeds_preference: tr("Chưa xác minh p95 hoặc p95 vượt mục tiêu.", "P95 is unverified or exceeds the target."),
    quality_unverified: tr("Chưa đủ bằng chứng về chất lượng.", "Insufficient quality evidence."),
    experiment_regressed_objective: tr("Thử nghiệm A/B ghi nhận mục tiêu giảm so với bản đang dùng.", "The A/B experiment underperformed the current policy."),
  };
}

function labelForChange(field: string) {
  const label = changeLabels()[field];
  if (label) return label;
  const route = /^rules\[([^/]+)\/([^\]]+)\]\.fallback_models$/.exec(field);
  if (!route) return field;
  return route[1] === "default" ? `${tr("Model dự phòng", "Fallback model")} · ${route[2]}` : `${tr("Model dự phòng", "Fallback model")} · ${route[1]}/${route[2]}`;
}

export function PolicyAdvisorPanel({ apps, policies, actorId, refresh }: {
  apps: Application[]; policies: PolicyVersion[]; actorId: string; refresh: () => Promise<void>;
}) {
  const [applicationId, setApp] = useState("");
  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">{tr("Trợ lý routing policy", "Routing policy assistant")}</h2>
      <label className="flex min-w-0 items-center gap-2 text-sm"><span className="shrink-0">{tr("Ứng dụng", "Application")}</span>
        <select className={input} value={applicationId} onChange={(event) => setApp(event.target.value)}>
          <option value="">{tr("Chọn ứng dụng", "Select an application")}</option>
          {apps.filter((app) => app.status === "active").map((app) => <option key={app.id} value={app.id}>{app.name}</option>)}
        </select>
      </label>
    </div>
    {applicationId && <div key={applicationId} className="space-y-4">
      <Advisor app={applicationId} actorId={actorId} refresh={refresh} />
      <RoutingExperiments app={applicationId} policies={policies.filter((policy) => policy.application_id === applicationId)} />
    </div>}
  </Card>;
}

function Advisor({ app, actorId, refresh }: { app: string; actorId: string; refresh: () => Promise<void> }) {
  const storageKey = `policy-chat:${actorId}:${app}`;
  const [session, setSession] = useState<string | null>(null);
  const [history, setHistory] = useState<ChatEntry[]>([]);
  const [message, setMessage] = useState("");
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [selected, select] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<{ message: string; session: string | null; key: string } | null>(null);
  const proposal = proposals.find((item) => item.id === selected);

  useEffect(() => {
    let alive = true;
    advisorApi.proposals(app).then(({ items }) => {
      if (alive) setProposals(items);
    }).catch((reason) => { if (alive) setError(messageOf(reason)); });
    const saved = sessionStorage.getItem(storageKey);
    if (saved) {
      advisorApi.chat(app, saved).then(({ messages }) => {
        if (!alive) return;
        setSession(saved);
        setHistory(messages);
        select(messages.findLast((item) => item.proposal_id)?.proposal_id ?? "");
      }).catch(() => { if (alive) sessionStorage.removeItem(storageKey); });
    }
    return () => { alive = false; };
  }, [app, storageKey]);

  async function send(text: string) {
    if (busy || !text.trim()) return;
    setBusy(true);
    setError("");
    const old = pending.current;
    const retry = old?.message === text && old.session === session ? old : { message: text, session, key: newIdempotencyKey() };
    pending.current = retry;
    try {
      const turn = await advisorApi.postChat(app, text, session, retry.key);
      sessionStorage.setItem(storageKey, turn.session_id);
      setSession(turn.session_id);
      setMessage("");
      const { messages } = await advisorApi.chat(app, turn.session_id);
      setHistory(messages);
      pending.current = null;
      if (turn.proposal_id) {
        const item = await advisorApi.proposal(app, turn.proposal_id);
        setProposals((previous) => [item, ...previous.filter((entry) => entry.id !== item.id)]);
        select(item.id);
      }
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    if (!session) return;
    setBusy(true);
    try {
      await advisorApi.deleteChat(app, session);
      setSession(null);
      setHistory([]);
      setMessage("");
      sessionStorage.removeItem(storageKey);
      pending.current = null;
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
    <div className="min-w-0 space-y-3 rounded-md border border-[var(--line)] p-4">
      <div className="flex flex-wrap justify-between gap-2"><h3 className="font-medium">{tr("Chat theo ứng dụng", "Application chat")}</h3>
        {session && <button className={btnGhost} type="button" disabled={busy} onClick={clear}>{tr("Xóa phiên", "Clear session")}</button>}
      </div>
      <div className="max-h-72 space-y-2 overflow-y-auto break-words text-sm" role="log" aria-label={tr("Hội thoại", "Conversation")}>
        {history.map((entry, index) => {
          const badge = chatOutcomeBadge(entry.outcome, tr);
          return <p key={index} className="rounded-md bg-[var(--soft)] p-2">
            <span className="flex flex-wrap items-center gap-2">
              <strong>{entry.role === "user" ? tr("Bạn", "You") : tr("Trợ lý", "Assistant")}</strong>
              {badge && <StatusBadge tone={badge.tone}>{badge.label}</StatusBadge>}
            </span>
            <span>{entry.content ?? entry.answer}</span>
            {entry.latency_ms != null && <small className="mt-1 block text-[var(--muted)]">
              {formatLatency(entry.latency_ms)} · {entry.cost_usd == null ? tr("Chưa đo được chi phí", "Cost unavailable") : `${entry.cost_usd} USD`}
            </small>}
          </p>;
        })}
      </div>
      {!history.length && <div className="flex flex-wrap gap-2">{starter().map((text) =>
        <button type="button" className={btnGhost} key={text} disabled={busy} onClick={() => void send(text)}>{text}</button>)}</div>}
      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void send(message); }}>
        <label className="block text-sm" htmlFor="policy-advisor-message">{tr("Tin nhắn", "Message")}</label>
        <textarea className={input} id="policy-advisor-message" value={message}
          onChange={(event) => setMessage(event.target.value)} maxLength={4000} rows={3} />
        <button type="submit" className={btnPrimary} disabled={busy || !message.trim()}>{busy ? tr("Đang xử lý…", "Processing…") : tr("Gửi", "Send")}</button>
      </form>
      <ErrorNote message={error} />
      <PreferenceEditor app={app} onSave={async () => setProposals((await advisorApi.proposals(app)).items)} />
    </div>
    <div className="min-w-0 space-y-3 rounded-md border border-[var(--line)] p-4">
      <h3 className="font-medium">{tr("Đề xuất policy", "Policy suggestions")}</h3>
      {proposals.length > 0 ? <label className="block text-sm">{tr("Đề xuất", "Suggestion")}
        <select className={input + " min-w-0"} value={selected} onChange={(event) => select(event.target.value)}>
          <option value="">{tr("Chọn đề xuất", "Select a suggestion")}</option>
          {proposals.map((item) => <option key={item.id} value={item.id}>
            {item.diff[0] ? labelForChange(item.diff[0].field) : item.mode} · {proposalStatus()[item.status]}
          </option>)}
        </select>
      </label> : <p className="text-sm text-[var(--muted)]">{tr("Chưa có đề xuất từ chat hoặc phân tích định kỳ.", "No suggestions yet from chat or scheduled analysis.")}</p>}
      {proposal && <ProposalCard key={proposal.id} app={app} proposal={proposal} onDecision={async () => {
        setProposals((await advisorApi.proposals(app)).items);
        await refresh();
      }} />}
    </div>
  </div>;
}

function ModelList({ ids }: { ids: string[] | string | null }) {
  return Array.isArray(ids) ? ids.length ? ids.map((id, index) =>
    <span key={id}>{index > 0 && ", "}<ModelName id={id} /></span>) : "—" : (ids ?? "—");
}

function ChangeValue({ field, value }: { field: string; value: ProposalValue }) {
  if (field === "application_id" && typeof value === "string") return <ApplicationName id={value} />;
  if (field === "smart_routing.strategy" && typeof value === "string") return strategyLabels()[value as RoutingStrategy] ?? value;
  if (field === "smart_routing.allowed_provider_ids" && Array.isArray(value)) return value.join(", ") || tr("Tất cả", "All");
  return typeof value === "number" ? value : <ModelList ids={value} />;
}

function RoutingSnapshot({ snapshot }: { snapshot: PolicyInput | null }) {
  if (!snapshot) return tr("Chưa có policy", "No policy");
  const objective = snapshot.smart_routing;
  if (!objective) return snapshot.rules.map((rule) =>
    <p key={`${rule.task_type}:${rule.difficulty}`}>{rule.task_type}/{rule.difficulty} · <ModelName id={rule.primary_model} /> → <ModelList ids={rule.fallback_models} /></p>);
  return <dl className="mt-1 space-y-1 break-words">
    <div><dt className="inline font-medium">{tr("Chiến lược", "Strategy")} · </dt><dd className="inline">{strategyLabels()[objective.strategy]}</dd></div>
    <div><dt className="inline font-medium">{tr("Phù hợp / chi phí / độ trễ", "Suitability / cost / latency")} · </dt><dd className="inline">
      {routingWeights(objective).map((value) => value.toFixed(2)).join(" / ")}
    </dd></div>
    <div><dt className="inline font-medium">{tr("Model được phép", "Allowed models")} · </dt><dd className="inline">
      {objective.allowed_model_ids.length ? <ModelList ids={objective.allowed_model_ids} /> : tr("Theo catalog và quyền ứng dụng", "Based on the catalog and application permissions")}
    </dd></div>
    <div><dt className="inline font-medium">{tr("Dự phòng ưu tiên", "Preferred fallback")} · </dt><dd className="inline">
      {objective.explicit_fallback_models.length ? <ModelList ids={objective.explicit_fallback_models} /> : tr("Router tự xếp", "Ranked by the router")}
    </dd></div>
    <div><dt className="inline font-medium">{tr("Trần ước tính", "Estimated limit")} · </dt><dd className="inline">
      {objective.max_estimated_cost_usd == null ? "—" : `${objective.max_estimated_cost_usd} USD`}
    </dd></div>
    <div><dt className="inline font-medium">{tr("Trần chi phí", "Cost limit")} · </dt><dd className="inline">
      {snapshot.constraints.max_cost_per_request_usd == null ? "—" : `${snapshot.constraints.max_cost_per_request_usd} USD/request`}
    </dd></div>
  </dl>;
}

function ProposalCard({ app, proposal, onDecision }: { app: string; proposal: Proposal; onDecision: () => Promise<void> }) {
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const key = useRef<{ body: string; value: string } | null>(null);
  const { observed, signal, estimates, smart_routing_signal: smartSignal } = proposal.evidence;
  const traceIds = smartSignal?.trace_ids ?? (signal ? [...new Set([...signal.timeout_trace_ids, ...signal.candidate_trace_ids])] : []);
  const decision = proposal.decision;

  async function decide(action: Decision["action"]) {
    const body = JSON.stringify([action, reason]);
    if (key.current?.body !== body) key.current = { body, value: newIdempotencyKey() };
    setBusy(true);
    setError("");
    try {
      await advisorApi.decide(app, proposal, action, reason, key.current.value);
      await onDecision();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return <div className="space-y-3 text-sm">
    <div className="flex flex-wrap items-center gap-2">
      <StatusBadge tone={proposal.status === "draft_created" ? "green" : "gray"}>{proposalStatus()[proposal.status]}</StatusBadge>
      {proposal.validation.valid && <StatusBadge tone="green">{tr("Cấu hình hợp lệ", "Valid configuration")}</StatusBadge>}
      <span>{proposal.base?.version ?? (proposal.effective
        ? `${proposal.before?.scope === "shared" ? tr("Policy dùng chung", "Shared policy") : tr("Policy toàn hệ thống", "System-wide policy")} · ${proposal.effective.version}`
        : tr("Chưa có policy", "No policy"))}</span>
    </div>
    <div className="overflow-x-auto"><table className="w-full text-left">
      <thead><tr><th className="p-2">{tr("Thay đổi", "Change")}</th><th className="p-2">{tr("Trước", "Before")}</th><th className="p-2">{tr("Sau", "After")}</th></tr></thead>
      <tbody>{proposal.diff.map((change) => <tr key={change.field} className="border-t border-[var(--line)]">
        <th className="break-all p-2 font-medium">{labelForChange(change.field)}</th>
        <td className="p-2"><ChangeValue field={change.field} value={change.before} /></td>
        <td className="p-2"><ChangeValue field={change.field} value={change.after} /></td>
      </tr>)}</tbody>
    </table></div>
    <details>
      <summary className="cursor-pointer font-medium">{tr("Cấu hình policy và bằng chứng", "Policy configuration and evidence")}</summary>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {([[tr("Trước", "Before"), proposal.before], [tr("Sau", "After"), proposal.after]] as const).map(([label, snapshot]) =>
          <div key={label} className="min-w-0 rounded-md bg-[var(--soft)] p-2">
            <h4 className="font-medium">{label}</h4>
            <RoutingSnapshot snapshot={snapshot} />
          </div>)}
      </div>
      <p className="mt-2">{tr("Đã quan sát", "Observed")} {observed.requests} {tr("yêu cầu", "requests")}, {observed.cost_coverage} {tr("có chi phí", "priced")}, p95 {formatLatency(observed.p95_ms ?? null)}{observed.truncated && tr(" · Mẫu đã giới hạn", " · Sample limited")}.</p>
      {signal && <p>{signal.unrecovered_timeouts} {tr("timeout chưa phục hồi", "unrecovered timeouts")} · {signal.candidate_successes} {tr("lượt thành công của ứng viên", "successful candidate calls")}.</p>}
      {smartSignal && <div className="mt-2 space-y-1">
        <p>{signalLabels()[smartSignal.signal]} · {smartSignal.sample_count} {tr("request đủ điều kiện", "eligible requests")}</p>
        {smartSignal.candidate_model_id && <p>{tr("Model ứng viên", "Candidate model")} · <ModelName id={smartSignal.candidate_model_id} /></p>}
        {smartSignal.candidate_p95_ms !== null && <p>{tr("p95 mẫu", "Sample p95")} {smartSignal.observed_p95_ms} ms{tr(" · ứng viên", " · candidate")} {smartSignal.candidate_p95_ms} ms</p>}
        {smartSignal.candidate_mean_cost_usd !== null && <p>{tr("Chi phí trung bình", "Mean cost")} {smartSignal.observed_mean_cost_usd} USD{tr(" · ứng viên", " · candidate")} {smartSignal.candidate_mean_cost_usd} USD</p>}
        {smartSignal.signal === "reliability" && smartSignal.error_rate !== null && <p>{tr("Tỷ lệ lỗi", "Error rate")} {(Number(smartSignal.error_rate) * 100).toFixed(1)}%</p>}
        {smartSignal.remaining_budget_usd !== null && <p>{tr("Ngân sách còn lại", "Remaining budget")} {smartSignal.remaining_budget_usd} USD</p>}
      </div>}
      {estimates && <p>{tr("Dự trù F01: dư", "F01 remaining budget")} {estimates.remaining_budget_usd}, {tr("fallback cũ", "current fallback")} {estimates.current_fallback_reservation_usd}, {tr("ứng viên", "candidate")} {estimates.proposed_fallback_reservation_usd} USD.</p>}
      {traceIds.length > 0 && <ul className="break-all">{traceIds.map((id) =>
        <li key={id}><Link className="underline" href={requestTraceHref(id, { application_id: app })}>{id}</Link></li>)}</ul>}
      {proposal.evidence.assumptions?.map((value) => <p key={value}>{value}</p>)}
    </details>
    {!proposal.eligible && <ErrorNote message={[...proposal.validation.issues.map((item) => item.message),
      ...proposal.evidence.unmet_preferences.map((item) => preferenceLabels()[item] ?? item)].join(" · ")} />}
    {["pending_review", "stale"].includes(proposal.status) && <div className="space-y-2">
      <label className="block">{tr("Lý do quyết định", "Decision rationale")}
        <textarea className={input} value={reason} minLength={10} maxLength={500} onChange={(event) => setReason(event.target.value)} />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btnPrimary} disabled={proposal.status !== "pending_review" || !proposal.eligible || busy || reason.trim().length < 10}
          onClick={() => void decide("create_draft")}>{tr("Xác nhận tạo bản nháp", "Confirm draft creation")}</button>
        <button type="button" className={btnGhost} disabled={busy || reason.trim().length < 10}
          onClick={() => void decide("dismiss")}>{tr("Bỏ qua đề xuất", "Dismiss suggestion")}</button>
      </div>
    </div>}
    {decision?.draft_policy_id && decision.draft_version &&
      <Link className={btnGhost} href={policyVersionHref(decision.draft_policy_id, decision.draft_version)}>{tr("Mở bản nháp", "Open draft")}</Link>}
    <ErrorNote message={error} />
  </div>;
}

function PreferenceEditor({ app, onSave }: { app: string; onSave: () => Promise<void> }) {
  const [value, setValue] = useState<Preferences>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!value) return;
    const { version, objective, cost_limit_usd, p95_ms, quality_floor, scheduled } = value;
    setBusy(true);
    setError("");
    try {
      setValue(await advisorApi.savePreferences(app, { objective, cost_limit_usd, p95_ms, quality_floor, scheduled }, version));
      await onSave();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }
  return <details onToggle={(event) => {
    if (event.currentTarget.open && !value) void advisorApi.preferences(app).then(setValue).catch((reason) => setError(messageOf(reason)));
  }}>
    <summary className="cursor-pointer text-sm font-medium">{tr("Ưu tiên đã lưu và lịch phân tích", "Saved preferences and analysis schedule")}</summary>
    {value && <form onSubmit={save} className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
      <label>{tr("Mục tiêu", "Objective")}<select className={input} value={value.objective} onChange={(event) => setValue({ ...value, objective: event.target.value as Preferences["objective"] })}>
        <option value="reliability">{tr("Độ ổn định", "Reliability")}</option><option value="cost">{tr("Chi phí", "Cost")}</option><option value="latency">{tr("Độ trễ", "Latency")}</option>
      </select></label>
      <label>{tr("Trần USD/request", "Limit (USD/request)")}<input className={input} type="number" min="0.00000001" step="any" value={value.cost_limit_usd ?? ""}
        onChange={(event) => setValue({ ...value, cost_limit_usd: event.target.value || null })} /></label>
      <label>{tr("Mục tiêu p95 (ms)", "P95 target (ms)")}<input className={input} type="number" min="1" value={value.p95_ms ?? ""}
        onChange={(event) => setValue({ ...value, p95_ms: event.target.valueAsNumber || null })} /></label>
      <label>{tr("Điểm chất lượng tối thiểu", "Minimum quality score")}<input className={input} type="number" min="0" max="1" step="any" value={value.quality_floor ?? ""}
        onChange={(event) => setValue({ ...value, quality_floor: event.target.value || null })} /></label>
      <div className="col-span-full border-t border-[var(--line)] pt-2">
        <SettingSwitch label={tr("Phân tích mỗi ngày UTC", "Analyze daily (UTC)")} checked={value.scheduled}
          onChange={(scheduled) => setValue({ ...value, scheduled })} />
      </div>
      <button type="submit" className={btnGhost} disabled={busy}>{tr("Xác nhận lưu ưu tiên", "Save preferences")}</button>
    </form>}
    <ErrorNote message={error} />
  </details>;
}

