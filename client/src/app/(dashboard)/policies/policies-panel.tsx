"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { getEvaluationRun } from "@/lib/evaluations";
import { getToken, type Application } from "@/lib/f02Api";
import { fallbackErrors, f03Api, messageOf, type Activation, type ActivationReadiness, type CatalogModel, type PolicyList,
  type PolicyVersion, type RuntimeCheck } from "@/lib/f03Api";
import { GateChecksTable } from "../../evaluations/report-panels";
import { PolicyEditor } from "./policy-editor";

const unverifiedReasons: Record<Exclude<RuntimeCheck["reason"], null | "FINGERPRINT_MISMATCH">, string> = {
  RUNTIME_UNAVAILABLE: "backend không chạy chế độ policy active",
  EVIDENCE_UNAVAILABLE: "không còn đọc được bằng chứng hồi quy",
  FINGERPRINT_NOT_RECORDED: "bằng chứng không ghi cấu hình runtime",
};

function RuntimeStatus({ check }: { check?: RuntimeCheck }) {
  if (!check) return <span className="text-[var(--muted)]">Không kiểm tra</span>;
  if (check.status === "match") return <StatusBadge tone="green">Khớp bằng chứng</StatusBadge>;
  if (check.status === "drift") return <StatusBadge tone="red">Lệch bằng chứng</StatusBadge>;
  return <span className="flex flex-wrap items-center gap-2"><StatusBadge tone="amber">Chưa xác minh</StatusBadge>
    {check.reason && check.reason !== "FINGERPRINT_MISMATCH" &&
      <span className="text-xs text-[var(--muted)]">{unverifiedReasons[check.reason]}</span>}</span>;
}

async function readRegression(policy: PolicyVersion, runId: string, signal?: AbortSignal) {
  const token = getToken();
  if (!token) throw new Error("Vui lòng đăng nhập lại.");
  const result = await getEvaluationRun(token, runId, undefined, signal);
  if (result.status !== "completed") throw new Error("Lượt hồi quy chưa hoàn tất.");
  const { report, evidence } = result;
  if (result.run_id !== runId || report.run_id !== runId || report.kind !== "regression"
      || report.policy_id !== policy.id || report.policy_version !== policy.version
      || (evidence && (evidence.binding.policy_id !== policy.id || evidence.binding.policy_version !== policy.version
        || evidence.evaluation_run_id !== runId || evidence.report_id !== report.report_id
        || evidence.binding.candidate_snapshot_hash !== report.candidate_snapshot_hash))) {
    throw new Error("Báo cáo hồi quy không khớp phiên bản policy đang kiểm tra.");
  }
  return result;
}

const nextSteps: Record<string, string> = {
  VALIDATION_ERROR: "Sửa các trường dưới đây rồi lưu phiên bản mới.",
  EVIDENCE_MISSING: "Kiểm tra mã lượt chạy hoặc chạy hồi quy cho phiên bản này.",
  EVIDENCE_RUN_INCOMPLETE: "Đợi lượt chạy hoàn tất rồi kiểm tra lại.",
  RUN_NOT_COMPLETED: "Đợi lượt chạy hoàn tất rồi kiểm tra lại.",
  EVIDENCE_FAILED: "Xem tiêu chí chưa đạt, điều chỉnh policy và chạy lại hồi quy.",
  GATE_FAILED: "Xem tiêu chí chưa đạt, điều chỉnh policy và chạy lại hồi quy.",
  EVIDENCE_VERSION_MISMATCH: "Chọn báo cáo của đúng phiên bản hoặc chạy lại hồi quy.",
  SNAPSHOT_MISMATCH: "Chọn báo cáo khớp phiên bản và cấu hình hiện tại hoặc chạy lại hồi quy.",
  EVIDENCE_REVOKED: "Chạy lại hồi quy cho phiên bản này.",
  EVIDENCE_EXPIRED: "Chạy lại hồi quy cho phiên bản này.",
  NON_PRODUCTION_SOURCE: "Chọn lượt hồi quy live đủ điều kiện production.",
  EVIDENCE_INSUFFICIENT: "Bổ sung số đo còn thiếu rồi chạy lại hồi quy.",
  INSUFFICIENT_DATA: "Bổ sung số đo còn thiếu rồi chạy lại hồi quy.",
};

async function readReview(policy: PolicyVersion, runId: string, signal?: AbortSignal) {
  const [readiness, report] = await Promise.all([
    f03Api.activationReadiness(policy, runId),
    runId ? readRegression(policy, runId, signal).then(
      (result) => ({ report: result, reportError: "" }),
      (reason: unknown) => ({ report: undefined, reportError: messageOf(reason) }),
    ) : Promise.resolve({ report: undefined, reportError: "" }),
  ]);
  return { readiness, ...report, checkedAt: Date.now() };
}

function ReadinessStatus({ result, reportError, busy }: {
  result?: ActivationReadiness; reportError?: string; busy: boolean;
}) {
  if (!result && !busy) return null;
  const ready = result?.ready && !reportError;
  const active = result?.reason === "ALREADY_ACTIVE";
  const tip = result?.reason ? nextSteps[result.reason] : undefined;
  return <div className="space-y-2 rounded-md border border-[var(--line)] px-3 py-2 text-sm">
    <div role="status" className="flex flex-wrap items-center gap-2">
      {busy ? "Đang kiểm tra điều kiện kích hoạt…" : result && <>
        <StatusBadge tone={ready || active ? "green" : "amber"}>
          {active ? "Đang áp dụng" : ready ? "Có thể kích hoạt" : "Chưa thể kích hoạt"}
        </StatusBadge>
        {!active && <span>{result.ready && reportError ? reportError + " Hãy kiểm tra lại báo cáo." : result.message}</span>}
      </>}
    </div>
    {!busy && tip && <p className="text-[var(--muted)]">{tip}</p>}
    {!busy && result && result.issues.length > 0 && <ul className="list-disc space-y-1 pl-5 text-[var(--error)]">
      {result.issues.map((issue) => <li key={issue.code + issue.path}><code>{issue.path}</code> · {issue.message}</li>)}
    </ul>}
  </div>;
}

const expiredReadiness: ActivationReadiness = {
  ready: false, reason: "EVIDENCE_EXPIRED", message: "Bằng chứng hồi quy đã hết hiệu lực.", issues: [], valid_until: null,
};
const fixtureReadiness: ActivationReadiness = {
  ready: false, reason: "NON_PRODUCTION_SOURCE", message: "Lượt hồi quy dùng dữ liệu mẫu.", issues: [], valid_until: null,
};

function ReviewPolicy({ policy, initialRunId, refresh, close }: {
  policy: PolicyVersion; initialRunId: string;
  refresh: () => Promise<void>; close: () => void;
}) {
  const [runId, setRunId] = useState(initialRunId);
  const [review, setReview] = useState<Awaited<ReturnType<typeof readReview>>>();
  const [clock, setClock] = useState(0);
  const [confirmed, confirm] = useState(false);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    void readReview(policy, initialRunId, controller.signal).then((result) => {
      if (!controller.signal.aborted) setReview(result);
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
    setReview(undefined);
    confirm(false);
    void perform(async () => { setReview(await readReview(policy, runId.trim())); });
  }

  const report = review?.report;
  const isFixture = report?.execution_mode === "fixture";
  const expiresAt = Date.parse(review?.readiness.valid_until ?? "");
  const expired = Number.isFinite(expiresAt) && expiresAt <= Math.max(clock, review?.checkedAt ?? 0);

  useEffect(() => {
    if (!Number.isFinite(expiresAt) || expired) return;
    const delay = Math.max(0, Math.min(expiresAt - Date.now(), 2_147_483_647));
    const timer = window.setTimeout(() => { setClock(Date.now()); confirm(false); }, delay);
    return () => window.clearTimeout(timer);
  }, [expiresAt, expired, clock, review]);

  const readiness = expired ? expiredReadiness : review?.readiness.ready && isFixture ? fixtureReadiness : review?.readiness;
  const eligible = readiness?.ready && report;
  const activate = () => perform(async () => {
    if (!eligible || !confirmed) return;
    if (expiresAt <= Date.now()) {
      setClock(Date.now());
      confirm(false);
      return;
    }
    try {
      await f03Api.activate(policy, report.run_id);
    } catch (reason) {
      confirm(false);
      setReview(undefined);
      setReview(await readReview(policy, report.run_id).catch(() => undefined));
      throw reason;
    }
    await refresh();
    close();
  });

  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="font-semibold">{policy.name}</h2><code className="text-xs">{policy.version}</code></div>
      <button className={btnGhost} type="button" onClick={close}>Đóng</button>
    </div>
    <p className="text-sm">Thử model dự phòng khi: {fallbackErrors.filter((item) => policy.fallback_on.includes(item.id))
      .map((item) => item.label).join(", ") || "không có loại lỗi nào"}.</p>
    <form onSubmit={checkReport} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Regression held-out</h3>
        {policy.status === "draft" && <Link className={btnGhost} href={{ pathname: "/evaluations", query: {
          kind: "regression", policy_id: policy.id, policy_version: policy.version,
        } }}>Chạy hồi quy</Link>}
      </div>
      <label className="grid gap-1 text-sm">Mã lượt chạy hồi quy<input className={input} value={runId} disabled={busy}
        maxLength={128} onChange={(event) => {
          setRunId(event.target.value); setReview(undefined); confirm(false); setError("");
        }} /></label>
      <button className={btnGhost} type="submit" disabled={busy}>{runId.trim() ? "Kiểm tra báo cáo" : "Kiểm tra lại"}</button>
    </form>
    <ReadinessStatus result={readiness} reportError={review?.reportError} busy={busy} />
    {report && <div className="min-w-0 space-y-2">
      <p role="status" className="text-sm">
        <strong>{report.regression?.status.toUpperCase() ?? "Hoàn tất"}</strong>
        {report.execution_mode === "fixture" && " · Dữ liệu mẫu (fixture)"}
      </p>
      <p className="break-words text-sm text-[var(--muted)]">
        Dataset {report.report.dataset_version} · Baseline {report.report.baseline.baseline_model_id}
      </p>
      {report.regression && report.regression.checks.length > 0
        ? <GateChecksTable checks={report.regression.checks} />
        : <p className="text-sm text-[var(--muted)]">Báo cáo chưa có số đo theo tiêu chí hồi quy.</p>}
    </div>}
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={confirmed} onChange={(event) => confirm(event.target.checked)}
        disabled={busy || !eligible} />
      Xác nhận áp dụng phiên bản {policy.version}
    </label>
    <button className={btnPrimary} disabled={busy || !eligible || !confirmed}
      type="button" onClick={() => void activate()}>Kích hoạt phiên bản</button>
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
    setReview({ policy, runId: "" });
  }

  return <div className="space-y-4">
    <Card>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="font-semibold">Routing Policies</h2>
        <button className={btnPrimary} disabled={!models.some((model) => model.enabled)} type="button"
          onClick={() => { setReview(undefined); setEdit(null); }}>Tạo policy</button>
      </div>
      {!policies.production_gate_available && <p role="status" className="mb-4 text-sm text-[var(--muted)]">
        Chưa có nguồn hồi quy production từ F05. Cổng kích hoạt và khôi phục đang đóng.
      </p>}
      {drifted.length > 0 && <p role="alert" className="mb-4 rounded-md border border-[var(--error)] bg-red-50 px-3 py-2 text-sm text-[var(--error)]">
        Cấu hình đang chạy khác bằng chứng hồi quy của {drifted.map((check) => check.version).join(", ")}.
        Gateway vẫn phục vụ request. Chạy lại hồi quy trên cấu hình hiện tại trước khi kích hoạt hoặc khôi phục.
      </p>}
      <DataTable rows={policies.active_versions} rowKey={(row) => row.application_id ?? "global"}
        empty="Chưa có phiên bản production được kích hoạt." columns={[
          { header: "Phạm vi đang áp dụng", cell: (row) => row.application_id ? appNames.get(row.application_id) ?? row.application_id : "Toàn hệ thống" },
          { header: "Phiên bản đang áp dụng", cell: (row) => <code>{row.version}</code> },
          { header: "Cấu hình runtime", cell: (row) => <RuntimeStatus check={runtimeChecks.get(row.application_id)} /> },
        ]} />
      <DataTable rows={policies.items} rowKey={(policy) => policy.id} empty="Chưa có policy." columns={[
        { header: "Policy", cell: (row) => <strong>{row.name}</strong> },
        { header: "Phạm vi", cell: (row) => row.application_id ? appNames.get(row.application_id) ?? row.application_id : "Toàn hệ thống" },
        { header: "Phiên bản mới nhất", cell: (row) => <code>{row.version}</code> },
        { header: "Trạng thái", cell: (row) => <StatusBadge tone={row.status === "active" ? "green" : "gray"}>{row.status === "active" ? "Đang áp dụng" : "Bản nháp"}</StatusBadge> },
        { header: "Thao tác", cell: (row) => <div className="flex flex-wrap gap-2">
          <button className={btnGhost} type="button" onClick={() => inspect(row)}>Kiểm tra</button>
          <button className={btnGhost} type="button" onClick={() => { setReview(undefined); setEdit(row); }}>Sửa</button>
          <button className={btnGhost} disabled={loadingHistory} type="button" onClick={() => void showVersions(row)}>Phiên bản</button>
        </div> },
      ]} />
    </Card>
    <ErrorNote message={error} />
    {versions && <Card className="space-y-3">
      <div className="flex items-center justify-between gap-3"><h2 className="font-semibold">Phiên bản · {versions.name}</h2>
        <button className={btnGhost} type="button" onClick={() => setVersions(undefined)}>Đóng</button></div>
      <ul className="space-y-2">
        {versions.items.map((version) => <li className="flex flex-wrap items-center gap-2" key={version.version}>
          <code>{version.version}</code>
          {version.status === "active" && <StatusBadge tone="green">Đang áp dụng</StatusBadge>}
          <button className={btnGhost} type="button" onClick={() => inspect(version)}>Kiểm tra</button>
        </li>)}
      </ul>
    </Card>}
    {edit !== undefined && <PolicyEditor key={edit?.version ?? "new"} existing={edit} models={models} apps={apps}
      onCancel={() => setEdit(undefined)} onSaved={async (version) => {
        await refresh();
        setVersions(undefined);
        inspect(version);
      }} />}
    {review && <ReviewPolicy key={JSON.stringify([review.policy.id, review.policy.version, review.runId])}
      policy={review.policy} initialRunId={review.runId} refresh={async () => {
      setVersions(undefined);
      await refresh();
    }} close={() => setReview(undefined)} />}
    <Card>
      <h2 className="mb-4 font-semibold">Lịch sử kích hoạt</h2>
      <DataTable rows={history} rowKey={(row) => row.id} empty="Chưa có lượt kích hoạt." columns={[
        { header: "Thao tác", cell: (row) => row.action === "activate" ? "Kích hoạt" : "Khôi phục" },
        { header: "Phiên bản", cell: (row) => <code>{row.previous_version ? row.previous_version + " → " : ""}{row.version}</code> },
        { header: "Người xác nhận", cell: (row) => row.actor_id },
        { header: "Lượt hồi quy", cell: (row) => <code>{row.evaluation_run_id}</code> },
        { header: "Thời điểm", cell: (row) => new Date(row.created_at).toLocaleString("vi-VN") },
      ]} />
    </Card>
  </div>;
}
