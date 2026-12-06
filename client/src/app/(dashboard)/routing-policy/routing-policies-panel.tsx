"use client";

import { useState, type ReactNode } from "react";
import { Card, DataTable, EmptyState, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SharedPolicyDeploymentPanel } from "@/components/SharedPolicyDeploymentPanel";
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
import { PoliciesHeader, PolicyLibraryCard } from "../policies/policies-layout";
import { RoutingPolicyEditor } from "./routing-policy-editor";

function statusMeta(status: PolicyVersion["status"]) {
  if (status === "active") return [tr("Đang áp dụng", "Active"), "green"] as const;
  if (status === "superseded") return [tr("Phiên bản cũ", "Superseded"), "gray"] as const;
  return [tr("Bản nháp", "Draft"), "amber"] as const;
}

function RoutingStatusBadge({ policy }: { policy: PolicyVersion }) {
  const [label, tone] = policy.published_at
    ? [tr("Đã công bố", "Published"), "green"] as const
    : statusMeta(policy.status);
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
              await f03Api.activate(policy, reason.trim(), action);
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
  headerAction,
}: {
  policies: PolicyList;
  models: CatalogModel[];
  apps: Application[];
  history: Activation[];
  refresh: () => Promise<void>;
  headerAction?: ReactNode;
}) {
  const [edit, setEdit] = useState<PolicyVersion | null | undefined>();
  const [review, setReview] = useState<PolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; appId: string | null; items: PolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const appPolicies = policies.items.filter((p) => p.scope === "shared" || p.application_id !== null);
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
      <PoliciesHeader tab="routing" actions={<>
        {headerAction}
          <button
            className={btnPrimary}
            type="button"
            disabled={!models.some((model) => model.enabled)}
            onClick={() => {
              setReview(undefined);
              setEdit(null);
            }}
          >
            + {tr("Tạo policy", "Create policy")}
          </button>
      </>} />
      <p className="text-sm text-[var(--muted)]">{tr(
        "Mỗi app áp dụng một Routing Policy. Một policy có thể dùng cho nhiều app.",
        "Each app uses one Routing Policy. A policy can be shared by multiple apps.",
      )}</p>

      {edit !== undefined && (
        <RoutingPolicyEditor
          existing={edit}
          existingPolicies={appPolicies}
          models={models}
          onCancel={() => setEdit(undefined)}
          onSaved={async (saved) => {
            setEdit(undefined);
            await refresh();
            setReview(saved);
          }}
        />
      )}

      {review?.scope === "shared" ? (
        <SharedPolicyDeploymentPanel
          key={review.version}
          policy={review}
          apps={apps}
          assignments={appActiveVersions}
          deploy={async (ids, reason) => {
            await f03Api.deploy(review, ids, reason);
            setVersions(undefined);
            await refresh();
          }}
          onClose={() => setReview(undefined)}
        />
      ) : review && (
        <ActivateRoutingPanel
          policy={review}
          appName={review.application_id ? appNames.get(review.application_id) ?? review.application_id : "—"}
          refresh={refresh}
          close={() => setReview(undefined)}
        />
      )}

      <ErrorNote message={error} />
      {appPolicies.length === 0 && <EmptyState>{tr("Chưa có Routing Policy.", "No Routing Policies yet.")}</EmptyState>}
      {appPolicies.map((row) => (
        <PolicyLibraryCard key={row.id} name={row.name} version={row.version} status={<RoutingStatusBadge policy={row} />}
          summary={row.smart_routing ? tr("Định tuyến động theo model với Jev", "Dynamic model routing with Jev")
            : tr("Định tuyến theo cấu hình tier cũ", "Legacy tier-based routing")}
          apps={appActiveVersions.flatMap(({ application_id, policy_id, version }) =>
            application_id && policy_id === row.id
              ? [{ id: application_id, name: appNames.get(application_id) ?? application_id, version }] : [])}
          actions={<>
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
                  {(row.scope === "shared" || row.status !== "active") && (
                    <button
                      className={btnPrimary}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setReview(row);
                      }}
                    >
                      {row.scope === "shared" ? tr("Áp dụng", "Apply")
                        : row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                    </button>
                  )}
          </>}
        />
      ))}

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
              { header: tr("Trạng thái", "Status"), cell: (row) => <RoutingStatusBadge policy={row} /> },
              { header: tr("App đang dùng phiên bản", "Apps on version"),
                cell: (row) => appActiveVersions.filter((item) => item.version === row.version).length },
              { header: "Hash", cell: (row) => <code className="text-xs">{row.config_hash.slice(0, 12)}</code> },
              {
                header: tr("Thao tác", "Action"),
                cell: (row) =>
                  row.scope !== "shared" && row.status === "active" ? (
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
                      {row.scope === "shared" ? tr("Áp dụng", "Apply")
                        : row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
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
