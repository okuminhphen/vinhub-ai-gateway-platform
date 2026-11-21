"use client";

import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { getEvaluationRun, type EvaluationRunView } from "@/lib/evaluations";
import { getToken, type Application } from "@/lib/f02Api";
import { f03Api, messageOf, type Activation, type CatalogModel, type PolicyList, type PolicyValidation, type PolicyVersion } from "@/lib/f03Api";
import { PolicyEditor } from "./policy-editor";

function ReviewPolicy({ policy, gateAvailable, refresh, close }: {
  policy: PolicyVersion; gateAvailable: boolean; refresh: () => Promise<void>; close: () => void;
}) {
  const [validation, setValidation] = useState<PolicyValidation>();
  const [runId, setRunId] = useState("");
  const [report, setReport] = useState<EvaluationRunView>();
  const [reportCheckedAt, setReportCheckedAt] = useState(0);
  const [confirmed, confirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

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
      const token = getToken();
      if (!token) throw new Error("Vui lòng đăng nhập lại.");
      const result = await getEvaluationRun(token, runId.trim());
      if (result.evidence && (result.evidence.binding.policy_id !== policy.id
          || result.evidence.binding.policy_version !== policy.version)) {
        throw new Error("Báo cáo hồi quy thuộc một phiên bản policy khác.");
      }
      setReport(result);
      setReportCheckedAt(Date.now());
    });
  }

  const evidence = report?.evidence;
  const eligible = gateAvailable && evidence?.eligible_for_production && evidence.regression.status === "pass"
    && evidence.binding.dataset_split === "held_out" && !evidence.revoked_at
    && evidence.valid_until !== null && Date.parse(evidence.valid_until) > reportCheckedAt;
  const activate = () => perform(async () => {
    if (!report || !eligible || !validation?.valid || !confirmed || policy.status === "active") return;
    if (!evidence?.valid_until || Date.parse(evidence.valid_until) <= Date.now()) {
      setReportCheckedAt(Date.now());
      confirm(false);
      throw new Error("Bằng chứng hồi quy đã hết hiệu lực.");
    }
    await f03Api.activate(policy, report.run_id);
    await refresh();
    close();
  });

  return <Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div><h2 className="font-semibold">{policy.name}</h2><code className="text-xs">{policy.version}</code></div>
      <button className={btnGhost} type="button" onClick={close}>Đóng</button>
    </div>
    <button className={btnGhost} disabled={busy} type="button" onClick={() => void perform(async () => {
      setValidation(await f03Api.validate(policy));
      confirm(false);
    })}>Kiểm tra cấu hình</button>
    {validation && (validation.valid ? <p role="status">Cấu hình hợp lệ.</p> :
      <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-[var(--error)]">
        {validation.issues.map((issue) => <li key={issue.code + issue.path}><code>{issue.path}</code> · {issue.message}</li>)}
      </ul>)}
    <form onSubmit={checkReport} className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold">Regression held-out</h3>
        <Link className={btnGhost} href="/evaluations">Xem Evaluation</Link>
      </div>
      <button className={btnGhost} type="button" disabled>Run Regression</button>
      <label className="grid gap-1 text-sm">Mã lượt chạy hồi quy<input className={input} value={runId} required disabled={busy}
        onChange={(event) => { setRunId(event.target.value); setReport(undefined); confirm(false); }} /></label>
      <button className={btnGhost} type="submit" disabled={busy || !runId.trim()}>Kiểm tra báo cáo</button>
    </form>
    {report && <p role="status" className="text-sm">
      {report.regression?.status.toUpperCase() ?? report.status}
      {report.status === "completed" && !eligible && " · Chưa có bằng chứng đủ điều kiện kích hoạt."}
    </p>}
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" checked={confirmed} onChange={(event) => confirm(event.target.checked)}
        disabled={busy || !eligible || !validation?.valid || policy.status === "active"} />
      Xác nhận áp dụng phiên bản {policy.version}
    </label>
    <button className={btnPrimary} disabled={busy || !eligible || !validation?.valid || !confirmed || policy.status === "active"}
      type="button" onClick={() => void activate()}>Kích hoạt phiên bản</button>
    <ErrorNote message={error} />
  </Card>;
}

export function PoliciesPanel({ policies, models, apps, history, refresh }: {
  policies: PolicyList; models: CatalogModel[]; apps: Application[]; history: Activation[]; refresh: () => Promise<void>;
}) {
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; items: PolicyVersion[] }>();
  const [error, setError] = useState("");
  const [loadingHistory, setLoadingHistory] = useState(false);
  const appNames = new Map(apps.map((app) => [app.id, app.name]));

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
    setReview(policy);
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
      <DataTable rows={policies.active_versions} rowKey={(row) => row.application_id ?? "global"}
        empty="Chưa có phiên bản production được kích hoạt." columns={[
          { header: "Phạm vi đang áp dụng", cell: (row) => row.application_id ? appNames.get(row.application_id) ?? row.application_id : "Toàn hệ thống" },
          { header: "Phiên bản đang áp dụng", cell: (row) => <code>{row.version}</code> },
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
    {review && <ReviewPolicy key={review.version} policy={review} gateAvailable={policies.production_gate_available} refresh={async () => {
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
