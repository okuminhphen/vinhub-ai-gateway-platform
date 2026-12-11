"use client";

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

const starter = ["Tối ưu policy hiện tại cho tôi", "Đề xuất policy đầu tiên cho ứng dụng này"];
const proposalStatus = { pending_review: "Chờ duyệt", draft_created: "Đã tạo draft", dismissed: "Đã bỏ qua", stale: "Đã cũ" };
const strategyLabels: Record<RoutingStrategy, string> = {
  balanced: "Cân bằng", cost_optimized: "Ưu tiên chi phí", latency_optimized: "Ưu tiên độ trễ",
  quality_optimized: "Ưu tiên chất lượng", custom: "Tùy chỉnh",
};
const signalLabels = {
  fallback: "Lỗi chưa phục hồi", latency: "Độ trễ", cost: "Chi phí", reliability: "Tỷ lệ lỗi",
};
const changeLabels: Record<string, string> = {
  application_id: "Phạm vi áp dụng",
  "smart_routing.strategy": "Chiến lược",
  "smart_routing.suitability_weight": "Trọng số phù hợp",
  "smart_routing.cost_weight": "Trọng số chi phí",
  "smart_routing.latency_weight": "Trọng số độ trễ",
  "smart_routing.allowed_model_ids": "Model được phép",
  "smart_routing.allowed_provider_ids": "Nhà cung cấp được phép",
  "smart_routing.explicit_fallback_models": "Model dự phòng ưu tiên",
  "smart_routing.max_estimated_cost_usd": "Trần ước tính (USD/request)",
  "smart_routing.min_selection_probability": "Xác suất chọn tối thiểu",
  "constraints.max_cost_per_request_usd": "Trần chi phí (USD/request)",
  "constraints.max_latency_ms": "Trần độ trễ (ms)",
  "constraints.quality_floor": "Điểm chất lượng tối thiểu",
};
const preferenceLabels: Record<string, string> = {
  policy_cost_limit_not_enforced: "Chưa áp dụng trần chi phí yêu cầu.",
  latency_unverified_or_exceeds_preference: "Chưa xác minh p95 hoặc p95 vượt mục tiêu.",
  quality_unverified: "Chưa đủ bằng chứng về chất lượng.",
  experiment_regressed_objective: "Thử nghiệm A/B ghi nhận mục tiêu giảm so với bản đang dùng.",
};

function labelForChange(field: string) {
  if (changeLabels[field]) return changeLabels[field];
  const route = /^rules\[([^/]+)\/([^\]]+)\]\.fallback_models$/.exec(field);
  if (!route) return field;
  return route[1] === "default" ? `Model dự phòng · ${route[2]}` : `Model dự phòng · ${route[1]}/${route[2]}`;
}

export function PolicyAdvisorPanel({ apps, policies, actorId, refresh }: {
  apps: Application[]; policies: PolicyVersion[]; actorId: string; refresh: () => Promise<void>;
}) {
  const [applicationId, setApp] = useState("");
  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <h2 className="text-lg font-semibold">Trợ lý routing policy</h2>
      <label className="flex min-w-0 items-center gap-2 text-sm"><span className="shrink-0">Ứng dụng</span>
        <select className={input} value={applicationId} onChange={(event) => setApp(event.target.value)}>
          <option value="">Chọn ứng dụng</option>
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
      <div className="flex flex-wrap justify-between gap-2"><h3 className="font-medium">Chat theo ứng dụng</h3>
        {session && <button className={btnGhost} type="button" disabled={busy} onClick={clear}>Xóa phiên</button>}
      </div>
      <div className="max-h-72 space-y-2 overflow-y-auto break-words text-sm" role="log" aria-label="Hội thoại">
        {history.map((entry, index) => {
          const badge = chatOutcomeBadge(entry.outcome);
          return <p key={index} className="rounded-md bg-[var(--soft)] p-2">
            <span className="flex flex-wrap items-center gap-2">
              <strong>{entry.role === "user" ? "Bạn" : "Trợ lý"}</strong>
              {badge && <StatusBadge tone={badge.tone}>{badge.label}</StatusBadge>}
            </span>
            <span>{entry.content ?? entry.answer}</span>
            {entry.latency_ms != null && <small className="mt-1 block text-[var(--muted)]">
              {entry.latency_ms.toLocaleString("vi-VN")} ms · {entry.cost_usd == null ? "Chưa đo được chi phí" : `${entry.cost_usd} USD`}
            </small>}
          </p>;
        })}
      </div>
      {!history.length && <div className="flex flex-wrap gap-2">{starter.map((text) =>
        <button type="button" className={btnGhost} key={text} disabled={busy} onClick={() => void send(text)}>{text}</button>)}</div>}
      <form className="space-y-2" onSubmit={(event) => { event.preventDefault(); void send(message); }}>
        <label className="block text-sm" htmlFor="policy-advisor-message">Tin nhắn</label>
        <textarea className={input} id="policy-advisor-message" value={message}
          onChange={(event) => setMessage(event.target.value)} maxLength={4000} rows={3} />
        <button type="submit" className={btnPrimary} disabled={busy || !message.trim()}>{busy ? "Đang xử lý…" : "Gửi"}</button>
      </form>
      <ErrorNote message={error} />
      <PreferenceEditor app={app} onSave={async () => setProposals((await advisorApi.proposals(app)).items)} />
    </div>
    <div className="min-w-0 space-y-3 rounded-md border border-[var(--line)] p-4">
      <h3 className="font-medium">Đề xuất policy</h3>
      {proposals.length > 0 ? <label className="block text-sm">Đề xuất
        <select className={input + " min-w-0"} value={selected} onChange={(event) => select(event.target.value)}>
          <option value="">Chọn đề xuất</option>
          {proposals.map((item) => <option key={item.id} value={item.id}>
            {item.diff[0] ? labelForChange(item.diff[0].field) : item.mode} · {proposalStatus[item.status]}
          </option>)}
        </select>
      </label> : <p className="text-sm text-[var(--muted)]">Chưa có đề xuất từ chat hoặc phân tích định kỳ.</p>}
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
  if (field === "smart_routing.strategy" && typeof value === "string") return strategyLabels[value as RoutingStrategy] ?? value;
  if (field === "smart_routing.allowed_provider_ids" && Array.isArray(value)) return value.join(", ") || "Tất cả";
  return typeof value === "number" ? value : <ModelList ids={value} />;
}

function RoutingSnapshot({ snapshot }: { snapshot: PolicyInput | null }) {
  if (!snapshot) return "Chưa có policy";
  const objective = snapshot.smart_routing;
  if (!objective) return snapshot.rules.map((rule) =>
    <p key={`${rule.task_type}:${rule.difficulty}`}>{rule.task_type}/{rule.difficulty} · <ModelName id={rule.primary_model} /> → <ModelList ids={rule.fallback_models} /></p>);
  return <dl className="mt-1 space-y-1 break-words">
    <div><dt className="inline font-medium">Chiến lược · </dt><dd className="inline">{strategyLabels[objective.strategy]}</dd></div>
    <div><dt className="inline font-medium">Phù hợp / chi phí / độ trễ · </dt><dd className="inline">
      {routingWeights(objective).map((value) => value.toFixed(2)).join(" / ")}
    </dd></div>
    <div><dt className="inline font-medium">Model được phép · </dt><dd className="inline">
      {objective.allowed_model_ids.length ? <ModelList ids={objective.allowed_model_ids} /> : "Theo catalog và quyền ứng dụng"}
    </dd></div>
    <div><dt className="inline font-medium">Dự phòng ưu tiên · </dt><dd className="inline">
      {objective.explicit_fallback_models.length ? <ModelList ids={objective.explicit_fallback_models} /> : "Router tự xếp"}
    </dd></div>
    <div><dt className="inline font-medium">Trần ước tính · </dt><dd className="inline">
      {objective.max_estimated_cost_usd == null ? "—" : `${objective.max_estimated_cost_usd} USD`}
    </dd></div>
    <div><dt className="inline font-medium">Trần chi phí · </dt><dd className="inline">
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
      <StatusBadge tone={proposal.status === "draft_created" ? "green" : "gray"}>{proposalStatus[proposal.status]}</StatusBadge>
      {proposal.validation.valid && <StatusBadge tone="green">Cấu hình hợp lệ</StatusBadge>}
      <span>{proposal.base?.version ?? (proposal.effective
        ? `${proposal.before?.scope === "shared" ? "Policy dùng chung" : "Policy toàn hệ thống"} · ${proposal.effective.version}`
        : "Chưa có policy")}</span>
    </div>
    <div className="overflow-x-auto"><table className="w-full text-left">
      <thead><tr><th className="p-2">Thay đổi</th><th className="p-2">Trước</th><th className="p-2">Sau</th></tr></thead>
      <tbody>{proposal.diff.map((change) => <tr key={change.field} className="border-t border-[var(--line)]">
        <th className="break-all p-2 font-medium">{labelForChange(change.field)}</th>
        <td className="p-2"><ChangeValue field={change.field} value={change.before} /></td>
        <td className="p-2"><ChangeValue field={change.field} value={change.after} /></td>
      </tr>)}</tbody>
    </table></div>
    <details>
      <summary className="cursor-pointer font-medium">Cấu hình policy và bằng chứng</summary>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        {([["Trước", proposal.before], ["Sau", proposal.after]] as const).map(([label, snapshot]) =>
          <div key={label} className="min-w-0 rounded-md bg-[var(--soft)] p-2">
            <h4 className="font-medium">{label}</h4>
            <RoutingSnapshot snapshot={snapshot} />
          </div>)}
      </div>
      <p className="mt-2">Đã quan sát {observed.requests} request, {observed.cost_coverage} có chi phí, p95 {observed.p95_ms ?? "—"} ms{observed.truncated && " · Mẫu đã giới hạn"}.</p>
      {signal && <p>{signal.unrecovered_timeouts} timeout chưa phục hồi · {signal.candidate_successes} lượt thành công của ứng viên.</p>}
      {smartSignal && <div className="mt-2 space-y-1">
        <p>{signalLabels[smartSignal.signal]} · {smartSignal.sample_count} request đủ điều kiện</p>
        {smartSignal.candidate_model_id && <p>Model ứng viên · <ModelName id={smartSignal.candidate_model_id} /></p>}
        {smartSignal.candidate_p95_ms !== null && <p>p95 mẫu {smartSignal.observed_p95_ms} ms · ứng viên {smartSignal.candidate_p95_ms} ms</p>}
        {smartSignal.candidate_mean_cost_usd !== null && <p>Chi phí trung bình {smartSignal.observed_mean_cost_usd} USD · ứng viên {smartSignal.candidate_mean_cost_usd} USD</p>}
        {smartSignal.signal === "reliability" && smartSignal.error_rate !== null && <p>Tỷ lệ lỗi {(Number(smartSignal.error_rate) * 100).toFixed(1)}%</p>}
        {smartSignal.remaining_budget_usd !== null && <p>Ngân sách còn lại {smartSignal.remaining_budget_usd} USD</p>}
      </div>}
      {estimates && <p>Dự trù F01: dư ${estimates.remaining_budget_usd}, fallback cũ ${estimates.current_fallback_reservation_usd}, ứng viên ${estimates.proposed_fallback_reservation_usd} USD.</p>}
      {traceIds.length > 0 && <ul className="break-all">{traceIds.map((id) =>
        <li key={id}><Link className="underline" href={requestTraceHref(id, { application_id: app })}>{id}</Link></li>)}</ul>}
      {proposal.evidence.assumptions?.map((value) => <p key={value}>{value}</p>)}
    </details>
    {!proposal.eligible && <ErrorNote message={[...proposal.validation.issues.map((item) => item.message),
      ...proposal.evidence.unmet_preferences.map((item) => preferenceLabels[item] ?? item)].join(" · ")} />}
    {["pending_review", "stale"].includes(proposal.status) && <div className="space-y-2">
      <label className="block">Lý do quyết định
        <textarea className={input} value={reason} minLength={10} maxLength={500} onChange={(event) => setReason(event.target.value)} />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btnPrimary} disabled={proposal.status !== "pending_review" || !proposal.eligible || busy || reason.trim().length < 10}
          onClick={() => void decide("create_draft")}>Xác nhận tạo draft</button>
        <button type="button" className={btnGhost} disabled={busy || reason.trim().length < 10}
          onClick={() => void decide("dismiss")}>Bỏ qua đề xuất</button>
      </div>
    </div>}
    {decision?.draft_policy_id && decision.draft_version &&
      <Link className={btnGhost} href={policyVersionHref(decision.draft_policy_id, decision.draft_version)}>Mở bản nháp</Link>}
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
    <summary className="cursor-pointer text-sm font-medium">Ưu tiên đã lưu và lịch phân tích</summary>
    {value && <form onSubmit={save} className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
      <label>Mục tiêu<select className={input} value={value.objective} onChange={(event) => setValue({ ...value, objective: event.target.value as Preferences["objective"] })}>
        <option value="reliability">Độ ổn định</option><option value="cost">Chi phí</option><option value="latency">Độ trễ</option>
      </select></label>
      <label>Trần USD/request<input className={input} type="number" min="0.00000001" step="any" value={value.cost_limit_usd ?? ""}
        onChange={(event) => setValue({ ...value, cost_limit_usd: event.target.value || null })} /></label>
      <label>Mục tiêu p95 (ms)<input className={input} type="number" min="1" value={value.p95_ms ?? ""}
        onChange={(event) => setValue({ ...value, p95_ms: event.target.valueAsNumber || null })} /></label>
      <label>Điểm chất lượng tối thiểu<input className={input} type="number" min="0" max="1" step="any" value={value.quality_floor ?? ""}
        onChange={(event) => setValue({ ...value, quality_floor: event.target.value || null })} /></label>
      <div className="col-span-full border-t border-[var(--line)] pt-2">
        <SettingSwitch label="Phân tích mỗi ngày UTC" checked={value.scheduled}
          onChange={(scheduled) => setValue({ ...value, scheduled })} />
      </div>
      <button type="submit" className={btnGhost} disabled={busy}>Xác nhận lưu ưu tiên</button>
    </form>}
    <ErrorNote message={error} />
  </details>;
}

