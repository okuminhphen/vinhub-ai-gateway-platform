"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { getEvaluationRun, type EvaluationRunView } from "@/lib/evaluations";
import { getToken, type Application } from "@/lib/f02Api";
import { fallbackErrors, f03Api, messageOf, type Activation, type CatalogModel, type PolicyList, type PolicyValidation,
  type PolicyVersion, type RuntimeCheck } from "@/lib/f03Api";
import { GateChecksTable } from "../../evaluations/report-panels";
import { PolicyEditor } from "./policy-editor";
import { localeTag, tr } from "@/lib/i18n";

const policyStatus = {
  get draft() { return [tr("Bản nháp", "Draft"), "gray"] as const; },
  get evaluating() { return [tr("Đang đánh giá", "Evaluating"), "amber"] as const; },
  get passed() { return [tr("Hồi quy đạt", "Regression passed"), "green"] as const; },
  get failed() { return [tr("Hồi quy trượt", "Regression failed"), "red"] as const; },
  get expired() { return [tr("Bằng chứng hết hiệu lực", "Evidence expired"), "amber"] as const; },
  get active() { return [tr("Đang áp dụng", "Active"), "green"] as const; },
  get superseded() { return [tr("Đã thay thế", "Superseded"), "gray"] as const; },
} as const;

function PolicyStatusBadge({ status }: { status: PolicyVersion["status"] }) {
  const [label, tone] = policyStatus[status];
  return <StatusBadge tone={tone}>{label}</StatusBadge>;
}

const unverifiedReasons: Record<Exclude<RuntimeCheck["reason"], null | "FINGERPRINT_MISMATCH">, string> = {
  get RUNTIME_UNAVAILABLE() { return tr("backend không chạy chế độ policy active", "the backend is not running in active-policy mode"); },
  get EVIDENCE_UNAVAILABLE() { return tr("không còn đọc được bằng chứng hồi quy", "the regression evidence can no longer be read"); },
  get FINGERPRINT_NOT_RECORDED() { return tr("bằng chứng không ghi cấu hình runtime", "the evidence does not record the runtime configuration"); },
};

function RuntimeStatus({ check }: { check?: RuntimeCheck }) {
  if (!check) return <span className="text-[var(--muted)]">{tr("Không kiểm tra", "Not checked")}</span>;
  if (check.status === "match") return <StatusBadge tone="green">{tr("Khớp bằng chứng", "Matches evidence")}</StatusBadge>;
  if (check.status === "drift") return <StatusBadge tone="red">{tr("Lệch bằng chứng", "Differs from evidence")}</StatusBadge>;
  return <span className="flex flex-wrap items-center gap-2"><StatusBadge tone="amber">{tr("Chưa xác minh", "Not verified")}</StatusBadge>
    {check.reason && check.reason !== "FINGERPRINT_MISMATCH" &&
      <span className="text-xs text-[var(--muted)]">{unverifiedReasons[check.reason]}</span>}</span>;
}

async function readRegression(policy: PolicyVersion, runId: string, signal?: AbortSignal) {
  const token = getToken();
  if (!token) throw new Error(tr("Vui lòng đăng nhập lại.", "Please sign in again."));
  const result = await getEvaluationRun(token, runId, undefined, signal);
  if (result.status !== "completed") throw new Error(tr("Lượt hồi quy chưa hoàn tất.", "The regression run has not finished."));
  const { report, evidence } = result;
  if (result.run_id !== runId || report.run_id !== runId || report.kind !== "regression"
      || report.policy_id !== policy.id || report.policy_version !== policy.version
      || (evidence && (evidence.binding.policy_id !== policy.id || evidence.binding.policy_version !== policy.version
        || evidence.evaluation_run_id !== runId || evidence.report_id !== report.report_id
        || evidence.binding.candidate_snapshot_hash !== report.candidate_snapshot_hash))) {
    throw new Error(tr("Báo cáo hồi quy không khớp phiên bản policy đang kiểm tra.", "The regression report does not match the policy version being checked."));
  }
  return result;
}

function readApprover(config: object | null | undefined) {
  if (config && "approved_by" in config && typeof config.approved_by === "string") return config.approved_by;
}

function ReviewPolicy({ policy, gateAvailable, initialRunId, refresh, close }: {
  policy: PolicyVersion; gateAvailable: boolean; initialRunId: string;
  refresh: () => Promise<void>; close: () => void;
}) {
  const [validation, setValidation] = useState<PolicyValidation>();
  const [runId, setRunId] = useState(initialRunId);
  const [report, setReport] = useState<Extract<EvaluationRunView, { status: "completed" }>>();
  const [reportCheckedAt, setReportCheckedAt] = useState(0);
  const [confirmed, confirm] = useState(false);
  const [reason, setReason] = useState("");
  const action = policy.status === "superseded" ? "rollback" : "activate";
  const reasonValid = reason.trim().length >= 10;
  const actionLabel = action === "rollback" ? tr("Khôi phục phiên bản", "Restore version") : tr("Kích hoạt phiên bản", "Activate version");
  const [busy, setBusy] = useState(Boolean(initialRunId));
  const [error, setError] = useState("");

  useEffect(() => {
    if (!initialRunId) return;
    const controller = new AbortController();
    void readRegression(policy, initialRunId, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      setReport(result);
      setReportCheckedAt(Date.now());
    }).catch((reason: unknown) => {
      if (!controller.signal.aborted) setError(messageOf(reason));
    }).finally(() => {
      if (!controller.signal.aborted) setBusy(false);
    });
    return () => controller.abort();
  }, [policy, initialRunId]);

  async function perform(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try { await action(); } catch (reason) { setError(messageOf(reason)); } finally { setBusy(false); }
  }

  function checkReport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setReport(undefined);
    confirm(false);
    void perform(async () => {
      setReport(await readRegression(policy, runId.trim()));
      setReportCheckedAt(Date.now());
    });
  }

  const evidence = report?.evidence;
  const expiresAt = Date.parse(evidence?.valid_until ?? "");
  const expired = Number.isFinite(expiresAt) && expiresAt <= reportCheckedAt;

  useEffect(() => {
    if (!Number.isFinite(expiresAt) || expired) return;
    const delay = Math.max(0, Math.min(expiresAt - Date.now(), 2_147_483_647));
    const timer = window.setTimeout(() => { setReportCheckedAt(Date.now()); confirm(false); }, delay);
    return () => window.clearTimeout(timer);
  }, [expiresAt, expired, reportCheckedAt]);

  const eligible = gateAvailable && report?.execution_mode === "live" && report.report.execution_mode === "live"
    && report.report.eligible_for_production && report.regression?.status === "pass"
    && evidence?.execution_mode === "live" && evidence.eligible_for_production && evidence.regression.status === "pass"
    && evidence.binding.dataset_split === "held_out" && !evidence.revoked_at
    && Date.parse(evidence.completed_at) <= reportCheckedAt && expiresAt > reportCheckedAt;
  const activate = () => perform(async () => {
    if (!report || !eligible || !validation?.valid || !confirmed || !reasonValid || policy.status === "active") return;
    if (!evidence?.valid_until || Date.parse(evidence.valid_until) <= Date.now()) {
      setReportCheckedAt(Date.now());
      confirm(false);
      throw new Error(tr("Bằng chứng hồi quy đã hết hiệu lực.", "The regression evidence has expired."));
    }
    await f03Api.activate(policy, report.run_id, reason.trim(), action);
    await refresh();
    close();
  });

  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="font-semibold">{policy.name}</h2><code className="text-xs">{policy.version}</code></div>
      <button className={btnGhost} type="button" onClick={close}>{tr("Đóng", "Close")}</button>
    </div>
    <p className="text-sm">{tr("Thử model dự phòng khi:", "Try the fallback model on:")}{" "}{fallbackErrors.filter((item) => policy.fallback_on.includes(item.id))
      .map((item) => item.label).join(", ") || tr("không có loại lỗi nào", "no error types")}.</p>
    <button className={btnGhost} disabled={busy} type="button" onClick={() => void perform(async () => {
      setValidation(await f03Api.validate(policy));
      confirm(false);
    })}>{tr("Kiểm tra cấu hình", "Check configuration")}</button>
    {validation && (validation.valid ? <p role="status">{tr("Cấu hình hợp lệ.", "Configuration is valid.")}</p> :
      <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-[var(--error)]">
        {validation.issues.map((issue) => <li key={issue.code + issue.path}><code>{issue.path}</code> · {issue.message}</li>)}
      </ul>)}
    <form onSubmit={checkReport} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Regression held-out</h3>
        {policy.status !== "active" && <Link className={btnGhost} href={{ pathname: "/evaluations", query: {
          kind: "regression", policy_id: policy.id, policy_version: policy.version,
        } }}>Run Regression</Link>}
      </div>
      <label className="grid gap-1 text-sm">{tr("Mã lượt chạy hồi quy", "Regression run ID")}<input className={input} value={runId} required disabled={busy}
        onChange={(event) => { setRunId(event.target.value); setReport(undefined); confirm(false); }} /></label>
      <button className={btnGhost} type="submit" disabled={busy || !runId.trim()}>{tr("Kiểm tra báo cáo", "Check report")}</button>
    </form>
    {report && <div className="min-w-0 space-y-2">
      <p role="status" className="text-sm">
        <strong>{report.regression?.status.toUpperCase() ?? tr("Hoàn tất", "Completed")}</strong>
        {report.execution_mode === "fixture" && tr(" · Dữ liệu mẫu (fixture)", " · Sample data (fixture)")}
        {expired && report.execution_mode !== "fixture" && tr(" · Bằng chứng đã hết hiệu lực.", " · Evidence has expired.")}
        {!eligible && tr(" · Chưa có bằng chứng đủ điều kiện kích hoạt.", " · No evidence eligible for activation yet.")}
      </p>
      <p className="break-words text-sm text-[var(--muted)]">
        Dataset {report.report.dataset_version} · Baseline {report.report.baseline.baseline_model_id}
      </p>
      {report.regression && report.regression.checks.length > 0
        ? <GateChecksTable checks={report.regression.checks} />
        : <p className="text-sm text-[var(--muted)]">{tr("Báo cáo chưa có số đo theo tiêu chí hồi quy.", "The report has no measurements for the regression criteria.")}</p>}
    </div>}
    <p className="text-sm text-[var(--muted)]">
      {tr("Người duyệt bộ tiêu chí ·", "Criteria approved by ·")}{" "}{(report ? readApprover(report.report.criteria) : policy.criteria_approved_by) ?? tr("Chưa ghi nhận", "Not recorded")}
    </p>
    {report && <p className="text-sm text-[var(--muted)]">
      {tr("Người duyệt rubric ·", "Rubric approved by ·")}{" "}{readApprover(report.report.rubric) ?? tr("Chưa ghi nhận", "Not recorded")}
    </p>}
    <label className="grid gap-1 text-sm">
      {tr("Lý do xác nhận", "Confirmation reason")}{" "}
      <textarea className={input} value={reason} minLength={10} maxLength={500} rows={2}
        aria-describedby="policy-reason-help" onChange={(event) => { setReason(event.target.value); confirm(false); }} />
      <span id="policy-reason-help" className="text-xs text-[var(--muted)]">{tr("Tối thiểu 10 ký tự. Lý do sẽ được lưu vào lịch sử.", "At least 10 characters. The reason is saved to history.")}</span>
    </label>
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={confirmed} onChange={(event) => confirm(event.target.checked)}
        disabled={busy || !eligible || !validation?.valid || policy.status === "active"} />
      {tr("Xác nhận", "Confirm")}{" "}{action === "rollback" ? tr("khôi phục", "restore") : tr("áp dụng", "apply")}{" "}{tr("phiên bản", "version")}{" "}{policy.version}
    </label>
    <button className={btnPrimary} disabled={busy || !eligible || !validation?.valid || !confirmed || !reasonValid || policy.status === "active"}
      type="button" onClick={() => void activate()}>{actionLabel}</button>
    <ErrorNote message={error} />
  </Card>;
}

export function PoliciesPanel({ policies, models, apps, history, refresh, linked }: {
  linked?: { policy: PolicyVersion; runId: string };
  policies: PolicyList; models: CatalogModel[]; apps: Application[]; history: Activation[]; refresh: () => Promise<void>;
}) {
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState(linked);
  const [versions, setVersions] = useState<{ name: string; items: PolicyVersion[] }>();
  const [error, setError] = useState("");
  const [loadingHistory, setLoadingHistory] = useState(false);
  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const runtimeChecks = new Map(policies.runtime_checks.map((check) => [check.application_id, check]));
  const drifted = policies.runtime_checks.filter((check) => check.status === "drift");

  async function showVersions(policy: PolicyVersion) {
    setLoadingHistory(true);
    setError("");
    try {
      setVersions({ name: policy.name, items: (await f03Api.versions(policy.id)).items });
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setLoadingHistory(false);
    }
  }

  function inspect(policy: PolicyVersion) {
    setEdit(undefined);
    setReview({ policy, runId: policy.latest_evaluation_run_id ?? "" });
  }

  return <div className="space-y-4">
    <Card>
      <h2 className="mb-1 font-semibold">{tr("Đang áp dụng", "Active now")}</h2>
      <p className="mb-4 text-sm text-[var(--muted)]">{tr("Phiên bản policy đang phục vụ request theo từng phạm vi.", "Policy versions currently serving requests, by scope.")}</p>
      {!policies.production_gate_available && <p role="status" className="mb-4 text-sm text-[var(--muted)]">
        {tr("Chưa có nguồn hồi quy production từ F05. Cổng kích hoạt và khôi phục đang đóng.", "No production regression source from F05 yet. Activation and restore are closed.")}{" "}
      </p>}
      {drifted.length > 0 && <p role="alert" className="mb-4 rounded-md border border-[var(--error)] bg-[var(--error-bg)] px-3 py-2 text-sm text-[var(--error)]">
        {tr("Cấu hình đang chạy khác bằng chứng hồi quy của", "The running configuration differs from the regression evidence of")}{" "}{drifted.map((check) => check.version).join(", ")}{tr(". Gateway vẫn phục vụ request. Chạy lại hồi quy trên cấu hình hiện tại trước khi kích hoạt hoặc khôi phục.", ". The Gateway still serves requests. Rerun the regression on the current configuration before activating or restoring.")}{" "}
      </p>}
      <DataTable rows={policies.active_versions} rowKey={(row) => row.application_id ?? "global"}
        empty={tr("Chưa có phiên bản production được kích hoạt.", "No production version has been activated.")} columns={[
          { header: tr("Phạm vi đang áp dụng", "Active scope"), cell: (row) => row.application_id ? appNames.get(row.application_id) ?? row.application_id : tr("Toàn hệ thống", "Whole system") },
          { header: tr("Phiên bản đang áp dụng", "Active version"), cell: (row) => <code>{row.version}</code> },
          { header: tr("Cấu hình runtime", "Runtime configuration"), cell: (row) => <RuntimeStatus check={runtimeChecks.get(row.application_id)} /> },
        ]} />
    </Card>
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Routing Policies</h2>
        <button className={btnPrimary} disabled={!models.some((model) => model.enabled)} type="button"
          onClick={() => { setReview(undefined); setEdit(null); }}>{tr("+ Tạo policy", "+ Create policy")}</button>
      </div>
      <DataTable rows={policies.items} rowKey={(policy) => policy.id} empty={tr("Chưa có policy.", "No policies yet.")} columns={[
        { header: "Policy", cell: (row) => <strong>{row.name}</strong> },
        { header: tr("Phạm vi", "Scope"), cell: (row) => row.application_id ? appNames.get(row.application_id) ?? row.application_id : tr("Toàn hệ thống", "Whole system") },
        { header: tr("Phiên bản mới nhất", "Latest version"), cell: (row) => <code>{row.version}</code> },
        { header: tr("Trạng thái", "Status"), cell: (row) => <PolicyStatusBadge status={row.status} /> },
        { header: tr("Hồi quy gần nhất", "Latest regression"), cell: (row) => <code>{row.latest_evaluation_run_id ?? "—"}</code> },
        { header: tr("Thao tác", "Actions"), cell: (row) => <div className="flex gap-2">
          <button className={btnGhost} type="button" onClick={() => inspect(row)}>{tr("Kiểm tra", "Check")}</button>
          <button className={btnGhost} type="button" onClick={() => { setReview(undefined); setEdit(row); }}>{tr("Sửa", "Edit")}</button>
          <button className={btnGhost} disabled={loadingHistory} type="button" onClick={() => void showVersions(row)}>{tr("Phiên bản", "Version")}</button>
        </div> },
      ]} />
    </Card>
    <ErrorNote message={error} />
    {versions && <Card className="space-y-3">
      <div className="flex items-center justify-between gap-3"><h2 className="font-semibold">{tr("Phiên bản ·", "Versions ·")}{" "}{versions.name}</h2>
        <button className={btnGhost} type="button" onClick={() => setVersions(undefined)}>{tr("Đóng", "Close")}</button></div>
      <ul className="space-y-2">
        {versions.items.map((version) => <li className="flex flex-wrap items-center gap-2" key={version.version}>
          <code>{version.version}</code>
          <PolicyStatusBadge status={version.status} />
          {version.latest_evaluation_run_id && <code>{version.latest_evaluation_run_id}</code>}
          <button className={btnGhost} type="button" onClick={() => inspect(version)}>{tr("Kiểm tra", "Check")}</button>
        </li>)}
      </ul>
    </Card>}
    {edit !== undefined && <PolicyEditor key={edit?.version ?? "new"} existing={edit} models={models} apps={apps}
      runtimeLimits={policies.runtime_limits}
      onCancel={() => setEdit(undefined)} onSaved={async (version) => {
        await refresh();
        setVersions(undefined);
        inspect(version);
      }} />}
    {review && <ReviewPolicy key={JSON.stringify([review.policy.id, review.policy.version, review.runId])}
      policy={review.policy} initialRunId={review.runId} gateAvailable={policies.production_gate_available} refresh={async () => {
      setVersions(undefined);
      await refresh();
    }} close={() => setReview(undefined)} />}
    <Card>
      <h2 className="mb-4 font-semibold">{tr("Lịch sử kích hoạt", "Activation history")}</h2>
      <DataTable rows={history} rowKey={(row) => row.id} empty={tr("Chưa có lượt kích hoạt.", "No activations yet.")} columns={[
        { header: tr("Thao tác", "Actions"), cell: (row) => row.action === "activate" ? tr("Kích hoạt", "Activate") : tr("Khôi phục", "Restore") },
        { header: tr("Phiên bản", "Version"), cell: (row) => <code>{row.previous_version ? row.previous_version + " → " : ""}{row.version}</code> },
        { header: tr("Người xác nhận", "Confirmed by"), cell: (row) => row.actor_id },
        { header: tr("Lượt hồi quy", "Regression run"), cell: (row) => <code>{row.evaluation_run_id}</code> },
        { header: tr("Lý do", "Reason"), cell: (row) => row.reason ?? tr("Chưa ghi nhận", "Not recorded") },
        { header: tr("Thời điểm", "Time"), cell: (row) => new Date(row.created_at).toLocaleString(localeTag()) },
      ]} />
    </Card>
  </div>;
}
