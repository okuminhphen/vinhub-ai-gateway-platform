"use client";

import { useState } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import {
  fallbackErrors,
  f03Api,
  messageOf,
  type Activation,
  type CatalogModel,
  type PolicyList,
  type PolicyValidation,
  type PolicyVersion,
} from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { RoutingPolicyEditor } from "./routing-policy-editor";

function statusMeta(status: PolicyVersion["status"]) {
  if (status === "active") return [tr("Đang áp dụng", "Active"), "green"] as const;
  if (status === "superseded") return [tr("Phiên bản cũ", "Superseded"), "gray"] as const;
  return [tr("Bản nháp", "Draft"), "amber"] as const;
}

function RoutingStatusBadge({ status }: { status: PolicyVersion["status"] }) {
  const [label, tone] = statusMeta(status);
  return <StatusBadge tone={tone}>{label}</StatusBadge>;
}

function ActivateRoutingPanel({
  policy,
  appName,
  refresh,
  close,
}: {
  policy: PolicyVersion;
  appName: string;
  refresh: () => Promise<void>;
  close: () => void;
}) {
  const [validation, setValidation] = useState<PolicyValidation>();
  const [confirmed, setConfirmed] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const action: Activation["action"] = policy.status === "superseded" ? "rollback" : "activate";
  const reasonValid = reason.trim().length >= 10;
  const actionLabel =
    action === "rollback"
      ? tr("Khôi phục phiên bản", "Restore version")
      : tr("Kích hoạt phiên bản", "Activate version");

  async function runAction(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="font-semibold">
            {policy.name} · <span className="text-[var(--muted)]">{appName}</span>
          </h3>
          <code className="text-xs text-[var(--muted)]">{policy.version}</code>
        </div>
        <button className={btnGhost} type="button" onClick={close}>
          {tr("Đóng", "Close")}
        </button>
      </div>

      <p className="text-sm text-[var(--muted)]">
        {tr("Thử model dự phòng khi:", "Fallback triggers:")}{" "}
        {fallbackErrors
          .filter((item) => policy.fallback_on.includes(item.id))
          .map((item) => item.label)
          .join(", ") || tr("không có", "none")}
      </p>

      <div className="flex flex-wrap items-center gap-3">
        <button
          className={btnGhost}
          type="button"
          disabled={busy}
          onClick={() =>
            void runAction(async () => {
              setValidation(await f03Api.validate(policy));
              setConfirmed(false);
            })
          }
        >
          {tr("Kiểm tra cấu hình", "Validate configuration")}
        </button>
        {validation?.valid && (
          <StatusBadge tone="green">{tr("Cấu hình hợp lệ", "Valid configuration")}</StatusBadge>
        )}
      </div>

      {validation && !validation.valid && (
        <ul role="alert" className="list-disc space-y-1 pl-5 text-sm text-[var(--error)]">
          {validation.issues.map((issue) => (
            <li key={issue.code + issue.path}>
              <code>{issue.path}</code> · {issue.message}
            </li>
          ))}
        </ul>
      )}

      <label className="grid gap-1 text-sm">
        {tr("Lý do áp dụng / khôi phục", "Activation / restore reason")}
        <textarea
          className={input}
          rows={2}
          minLength={10}
          maxLength={500}
          value={reason}
          placeholder={tr("Nhập tối thiểu 10 ký tự để lưu audit…", "Enter at least 10 characters for audit log…")}
          onChange={(event) => {
            setReason(event.target.value);
            setConfirmed(false);
          }}
        />
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={busy || !reasonValid || policy.status === "active" || (validation !== undefined && !validation.valid)}
          onChange={(event) => setConfirmed(event.target.checked)}
        />
        {tr("Xác nhận", "Confirm")}{" "}
        {action === "rollback" ? tr("khôi phục", "restore") : tr("kích hoạt", "activate")}{" "}
        <code>{policy.version}</code>{" "}
        {tr("cho ứng dụng", "for application")} <strong>{appName}</strong>
      </label>

      <ErrorNote message={error} />

      <div className="flex justify-end gap-2">
        <button className={btnGhost} type="button" onClick={close} disabled={busy}>
          {tr("Hủy", "Cancel")}
        </button>
        <button
          className={btnPrimary}
          type="button"
          disabled={
            busy ||
            !confirmed ||
            !reasonValid ||
            policy.status === "active" ||
            (validation !== undefined && !validation.valid)
          }
          onClick={() =>
            void runAction(async () => {
              await f03Api.activate(policy, null, reason.trim(), action);
              await refresh();
              close();
            })
          }
        >
          {busy ? tr("Đang xử lý…", "Applying…") : actionLabel}
        </button>
      </div>
    </Card>
  );
}

export function RoutingPoliciesPanel({
  policies,
  models,
  apps,
  history,
  refresh,
}: {
  policies: PolicyList;
  models: CatalogModel[];
  apps: Application[];
  history: Activation[];
  refresh: () => Promise<void>;
}) {
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; appId: string | null; items: PolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const appPolicies = policies.items.filter((p) => p.application_id !== null);
  const appActiveVersions = policies.active_versions.filter((v) => v.application_id !== null);

  async function showVersions(policy: PolicyVersion) {
    setLoadingVersions(true);
    setError("");
    try {
      const res = await f03Api.versions(policy.id);
      setVersions({ name: policy.name, appId: policy.application_id, items: res.items });
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setLoadingVersions(false);
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">{tr("Routing Policies đang áp dụng", "Active Routing Policies")}</h2>
            <p className="text-xs text-[var(--muted)]">
              {tr("Mỗi ứng dụng áp dụng tối đa 1 phiên bản Routing Policy tại một thời điểm.", "Each application runs at most one active Routing Policy version at a time.")}
            </p>
          </div>
          <button
            className={btnPrimary}
            type="button"
            disabled={!models.some((model) => model.enabled)}
            onClick={() => {
              setReview(undefined);
              setEdit(null);
            }}
          >
            {tr("Tạo Routing Policy", "Create Routing Policy")}
          </button>
        </div>

        <DataTable
          rows={appActiveVersions}
          rowKey={(row) => row.application_id ?? "unknown"}
          empty={tr("Chưa có ứng dụng nào kích hoạt Routing Policy.", "No application has an active Routing Policy yet.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
            },
            {
              header: tr("Phiên bản đang chạy", "Active version"),
              cell: (row) => <code>{row.version}</code>,
            },
            {
              header: tr("Trạng thái", "Status"),
              cell: () => <StatusBadge tone="green">{tr("Đang áp dụng", "Active")}</StatusBadge>,
            },
          ]}
        />
      </Card>

      {edit !== undefined && (
        <RoutingPolicyEditor
          existing={edit}
          existingPolicies={appPolicies}
          models={models}
          apps={apps}
          onCancel={() => setEdit(undefined)}
          onSaved={async (saved) => {
            setEdit(undefined);
            await refresh();
            setReview(saved);
          }}
        />
      )}

      {review && (
        <ActivateRoutingPanel
          policy={review}
          appName={review.application_id ? appNames.get(review.application_id) ?? review.application_id : "—"}
          refresh={refresh}
          close={() => setReview(undefined)}
        />
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Danh sách Routing Policy theo ứng dụng", "Application Routing Policies")}</h2>
        <ErrorNote message={error} />
        <DataTable
          rows={appPolicies}
          rowKey={(row) => row.id}
          empty={tr("Chưa có Routing Policy nào. Bấm “Tạo Routing Policy” để bắt đầu.", "No Routing Policies yet. Click “Create Routing Policy” to start.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
            },
            { header: tr("Tên policy", "Policy name"), cell: (row) => row.name },
            { header: tr("Phiên bản mới nhất", "Latest version"), cell: (row) => <code>{row.version}</code> },
            {
              header: tr("Trạng thái", "Status"),
              cell: (row) => <RoutingStatusBadge status={row.status} />,
            },
            {
              header: tr("Thao tác", "Actions"),
              cell: (row) => (
                <div className="flex flex-wrap gap-2">
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setReview(undefined);
                      setEdit(row);
                    }}
                  >
                    {tr("Phiên bản mới", "New version")}
                  </button>
                  <button
                    className={btnGhost}
                    type="button"
                    disabled={loadingVersions}
                    onClick={() => void showVersions(row)}
                  >
                    {tr("Lịch sử bản", "Versions")}
                  </button>
                  {row.status !== "active" && (
                    <button
                      className={btnPrimary}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setReview(row);
                      }}
                    >
                      {row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                    </button>
                  )}
                </div>
              ),
            },
          ]}
        />
      </Card>

      {versions && (
        <Card className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-semibold">
              {tr("Phiên bản của", "Versions of")} {versions.name}
            </h3>
            <button className={btnGhost} type="button" onClick={() => setVersions(undefined)}>
              {tr("Đóng", "Close")}
            </button>
          </div>
          <DataTable
            rows={versions.items}
            rowKey={(row) => row.version}
            empty={tr("Chưa có phiên bản.", "No versions.")}
            columns={[
              { header: tr("Phiên bản", "Version"), cell: (row) => <code>{row.version}</code> },
              { header: tr("Trạng thái", "Status"), cell: (row) => <RoutingStatusBadge status={row.status} /> },
              { header: "Hash", cell: (row) => <code className="text-xs">{row.config_hash.slice(0, 12)}</code> },
              {
                header: tr("Thao tác", "Action"),
                cell: (row) =>
                  row.status === "active" ? (
                    <span className="text-xs text-[var(--muted)]">{tr("Đang chạy", "Running")}</span>
                  ) : (
                    <button
                      className={btnGhost}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setReview(row);
                      }}
                    >
                      {row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                    </button>
                  ),
              },
            ]}
          />
        </Card>
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Lịch sử kích hoạt & khôi phục", "Activation & Rollback History")}</h2>
        <DataTable
          rows={history.filter((h) => h.application_id !== null)}
          rowKey={(row) => row.id}
          empty={tr("Chưa có lịch sử kích hoạt.", "No activation history yet.")}
          columns={[
            {
              header: tr("Ứng dụng", "Application"),
              cell: (row) => (row.application_id ? appNames.get(row.application_id) ?? row.application_id : "—"),
            },
            {
              header: tr("Hành động", "Action"),
              cell: (row) => (
                <StatusBadge tone={row.action === "rollback" ? "amber" : "green"}>
                  {row.action === "rollback" ? tr("Khôi phục", "Rollback") : tr("Kích hoạt", "Activate")}
                </StatusBadge>
              ),
            },
            {
              header: tr("Phiên bản", "Version"),
              cell: (row) => (
                <code className="text-xs">
                  {row.previous_version ? `${row.previous_version} → ${row.version}` : row.version}
                </code>
              ),
            },
            { header: tr("Lý do", "Reason"), cell: (row) => row.reason ?? "—" },
            { header: tr("Thời điểm", "Time"), cell: (row) => new Date(row.created_at).toLocaleString() },
          ]}
        />
      </Card>
    </div>
  );
}
