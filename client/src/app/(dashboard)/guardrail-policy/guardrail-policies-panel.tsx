"use client";

import { useEffect, useRef, useState } from "react";
import { Card, DataTable, EmptyState, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SharedPolicyDeploymentPanel } from "@/components/SharedPolicyDeploymentPanel";
import type { Application } from "@/lib/f02Api";
import { messageOf, type CatalogModel } from "@/lib/f03Api";
import {
  guardrailApi,
  type GuardrailActivation,
  type GuardrailPolicyList,
  type GuardrailPolicyVersion,
  type GuardrailPreset,
} from "@/lib/guardrailApi";
import { localeTag, tr } from "@/lib/i18n";
import { PoliciesHeader, PolicyLibraryCard } from "../policies/policies-layout";
import { GuardrailPolicyEditor } from "./guardrail-policy-editor";
import { GuardrailSimulator } from "./guardrail-simulator";

function GuardrailStatusBadge({ policy }: { policy: GuardrailPolicyVersion }) {
  if (policy.published_at) return <StatusBadge tone="green">{tr("Đã công bố", "Published")}</StatusBadge>;
  if (policy.status === "active") return <StatusBadge tone="green">{tr("Đang áp dụng", "Active")}</StatusBadge>;
  if (policy.status === "superseded") return <StatusBadge tone="gray">{tr("Phiên bản cũ", "Superseded")}</StatusBadge>;
  return <StatusBadge tone="amber">{tr("Bản nháp", "Draft")}</StatusBadge>;
}

function PostureSummary({ policy }: { policy: GuardrailPolicyVersion }) {
  return (
    <div className="flex flex-wrap gap-1">
      <StatusBadge tone={policy.pii.enabled ? "green" : "gray"}>
        PII: {policy.pii.enabled ? `${policy.pii.input_action}/${policy.pii.output_action}` : "off"}
      </StatusBadge>
      <StatusBadge tone={policy.prompt_injection.enabled ? (policy.prompt_injection.action === "block" ? "red" : "amber") : "gray"}>
        Injection: {policy.prompt_injection.enabled ? policy.prompt_injection.action : "off"}
      </StatusBadge>
      <StatusBadge tone={policy.egress.allow_external_providers ? "gray" : "green"}>
        {policy.egress.allow_external_providers ? "Ext OK" : "Internal Only"}
      </StatusBadge>
      {policy.content_filter.enabled && <StatusBadge tone="amber">DLP</StatusBadge>}
      {policy.output_guard.enabled && <StatusBadge tone="green">Output Guard</StatusBadge>}
    </div>
  );
}

function ActivateGuardrailPanel({
  policy,
  appName,
  detach,
  refresh,
  close,
}: {
  policy: GuardrailPolicyVersion;
  appName: string;
  detach?: { application_id: string; version: string };
  refresh: () => Promise<void>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    heading.current?.focus();
  }, []);

  const action = policy.status === "superseded" ? "rollback" : "activate";
  const version = detach?.version ?? policy.version;
  const allowed = Boolean(detach) || policy.status !== "active";
  const actionLabel = detach ? tr("Gỡ policy", "Detach policy")
    : action === "rollback" ? tr("Khôi phục phiên bản", "Restore version") : tr("Kích hoạt phiên bản", "Activate version");
  const reasonValid = reason.trim().length >= 10;

  async function apply() {
    setBusy(true);
    setError("");
    try {
      if (detach) {
        await guardrailApi.detach(policy.id, detach.application_id, detach.version, reason.trim());
      } else {
        await guardrailApi.activate(policy, reason.trim(), action);
      }
      await refresh();
      close();
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 ref={heading} tabIndex={-1} className="font-semibold">
            {policy.name} · <span className="text-[var(--muted)]">{appName}</span>
          </h3>
          <code className="text-xs text-[var(--muted)]">{version}</code>
        </div>
        <button className={btnGhost} type="button" onClick={close}>
          {tr("Đóng", "Close")}
        </button>
      </div>

      {!detach && <PostureSummary policy={policy} />}

      <label className="grid gap-1 text-sm">
        {tr("Lý do thay đổi", "Reason for change")}
        <textarea
          className={input}
          rows={2}
          minLength={10}
          maxLength={500}
          value={reason}
          placeholder={tr("Nhập tối thiểu 10 ký tự để lưu lịch sử kiểm toán…", "Enter at least 10 characters for audit log…")}
          onChange={(e) => {
            setReason(e.target.value);
            setConfirmed(false);
          }}
        />
      </label>

      <label className="flex items-center gap-2 text-sm">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={busy || !reasonValid || !allowed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />
        {tr("Xác nhận", "Confirm")} · {actionLabel} · <code>{version}</code> · <strong>{appName}</strong>
      </label>

      <ErrorNote message={error} />

      <div className="flex justify-end gap-2">
        <button className={btnGhost} type="button" onClick={close} disabled={busy}>
          {tr("Hủy", "Cancel")}
        </button>
        <button
          className={btnPrimary}
          type="button"
          disabled={busy || !confirmed || !reasonValid || !allowed}
          onClick={() => void apply()}
        >
          {busy ? tr("Đang xử lý…", "Applying…") : actionLabel}
        </button>
      </div>
    </Card>
  );
}

export function GuardrailPoliciesPanel({
  policies,
  presets,
  models,
  apps,
  history,
  refresh,
}: {
  policies: GuardrailPolicyList;
  presets: GuardrailPreset[];
  models: CatalogModel[];
  apps: Application[];
  history: GuardrailActivation[];
  refresh: () => Promise<void>;
}) {
  const [edit, setEdit] = useState<GuardrailPolicyVersion | null | undefined>();
  const [activateTarget, setActivateTarget] = useState<GuardrailPolicyVersion>();
  const [detachTarget, setDetachTarget] = useState<GuardrailPolicyList["active_versions"][number]>();
  const [simulateTarget, setSimulateTarget] = useState<GuardrailPolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; items: GuardrailPolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const policyById = new Map(policies.items.map((policy) => [policy.id, policy]));
  const detachPolicy = detachTarget && policyById.get(detachTarget.policy_id);
  const nameOf = (appId: string | null) => appId ? appNames.get(appId) ?? appId : tr("Dùng chung", "Shared");

  async function showVersions(policy: GuardrailPolicyVersion) {
    setLoadingVersions(true);
    setError("");
    try {
      const res = await guardrailApi.versions(policy.id);
      setVersions({ name: policy.name, items: res.items });
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setLoadingVersions(false);
    }
  }

  return (
    <div className="space-y-4">
      <PoliciesHeader tab="guardrail" actions={
          <button
            className={btnPrimary}
            type="button"
            onClick={() => {
              setActivateTarget(undefined);
              setSimulateTarget(undefined);
              setDetachTarget(undefined);
              setEdit(null);
            }}
          >
            + {tr("Tạo policy", "Create policy")}
          </button>
      } />
      <p className="text-sm text-[var(--muted)]">{tr(
        "Một app có thể áp dụng nhiều Guardrail Policy. Mỗi policy có thể dùng cho nhiều app.",
        "An app can enforce multiple Guardrail Policies. A policy can be shared by multiple apps.",
      )}</p>

      {detachTarget && detachPolicy && (
        <ActivateGuardrailPanel
          key={`${detachTarget.application_id}:${detachTarget.version}`}
          policy={detachPolicy}
          appName={nameOf(detachTarget.application_id)}
          detach={detachTarget}
          refresh={refresh}
          close={() => setDetachTarget(undefined)}
        />
      )}

      {edit !== undefined && (
        <GuardrailPolicyEditor
          existing={edit}
          existingPolicies={policies.items}
          presets={presets}
          models={models}
          onCancel={() => setEdit(undefined)}
          onSaved={async (saved) => {
            setEdit(undefined);
            await refresh();
            setActivateTarget(saved);
          }}
        />
      )}

      {activateTarget?.scope === "shared" ? (
        <SharedPolicyDeploymentPanel
          key={activateTarget.version}
          policy={activateTarget}
          apps={apps}
          assignments={policies.active_versions.filter((item) => item.policy_id === activateTarget.id)}
          deploy={async (ids, reason) => {
            await guardrailApi.deploy(activateTarget, ids, reason);
            setVersions(undefined);
            await refresh();
          }}
          onClose={() => setActivateTarget(undefined)}
        />
      ) : activateTarget && (
        <ActivateGuardrailPanel
          policy={activateTarget}
          appName={nameOf(activateTarget.application_id)}
          refresh={refresh}
          close={() => setActivateTarget(undefined)}
        />
      )}

      {simulateTarget && (
        <GuardrailSimulator
          policy={simulateTarget}
          appName={nameOf(simulateTarget.application_id)}
          close={() => setSimulateTarget(undefined)}
        />
      )}

      <ErrorNote message={error} />
      {policies.items.length === 0 && <EmptyState>{tr("Chưa có Guardrail Policy.", "No Guardrail Policies yet.")}</EmptyState>}
      {policies.items.map((row) => (
        <PolicyLibraryCard key={row.id} name={row.name} version={row.version} status={<GuardrailStatusBadge policy={row} />}
          summary={row.description || <PostureSummary policy={row} />}
          apps={policies.active_versions.filter((item) => item.policy_id === row.id).map((assignment) => ({
            id: assignment.application_id,
            name: nameOf(assignment.application_id),
            version: assignment.version,
            action: <button className={btnGhost} type="button" onClick={() => {
              setEdit(undefined);
              setActivateTarget(undefined);
              setSimulateTarget(undefined);
              setDetachTarget(assignment);
            }}>{tr("Gỡ policy", "Detach policy")}</button>,
          }))}
          actions={<>
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setActivateTarget(undefined);
                      setSimulateTarget(undefined);
                      setDetachTarget(undefined);
                      setEdit(row);
                    }}
                  >
                    {tr("Phiên bản mới", "New version")}
                  </button>
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setEdit(undefined);
                      setActivateTarget(undefined);
                      setDetachTarget(undefined);
                      setSimulateTarget(row);
                    }}
                  >
                    {tr("Kiểm thử", "Simulate")}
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
                        setSimulateTarget(undefined);
                        setDetachTarget(undefined);
                        setActivateTarget(row);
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
              { header: tr("Cấu hình bảo vệ", "Posture"), cell: (row) => <PostureSummary policy={row} /> },
              { header: tr("Trạng thái", "Status"), cell: (row) => <GuardrailStatusBadge policy={row} /> },
              { header: tr("App đang dùng phiên bản", "Apps on version"),
                cell: (row) => policies.active_versions.filter((item) => item.version === row.version).length },
              { header: "Hash", cell: (row) => <code className="text-xs">{row.config_hash.slice(0, 12)}</code> },
              {
                header: tr("Thao tác", "Actions"),
                cell: (row) => (
                  <div className="flex flex-wrap gap-2">
                    <button
                      className={btnGhost}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setActivateTarget(undefined);
                        setSimulateTarget(row);
                      }}
                    >
                      {tr("Kiểm thử", "Simulate")}
                    </button>
                    {(row.scope === "shared" || row.status !== "active") && (
                      <button
                        className={btnGhost}
                        type="button"
                        onClick={() => {
                          setEdit(undefined);
                          setSimulateTarget(undefined);
                          setActivateTarget(row);
                        }}
                      >
                        {row.scope === "shared" ? tr("Áp dụng", "Apply")
                          : row.status === "superseded" ? tr("Khôi phục", "Restore") : tr("Kích hoạt", "Activate")}
                      </button>
                    )}
                  </div>
                ),
              },
            ]}
          />
        </Card>
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Lịch sử áp dụng Guardrail", "Guardrail assignment history")}</h2>
        <DataTable
          rows={history}
          rowKey={(row) => row.id}
          empty={tr("Chưa có lịch sử kích hoạt Guardrail.", "No guardrail activation history yet.")}
          columns={[
            { header: tr("Ứng dụng", "Application"), cell: (row) => nameOf(row.application_id) },
            {
              header: tr("Hành động", "Action"),
              cell: (row) => (
                <StatusBadge tone={row.action === "activate" ? "green" : "amber"}>
                  {row.action === "detach" ? tr("Đã gỡ", "Detached")
                    : row.action === "rollback" ? tr("Khôi phục", "Rollback") : tr("Kích hoạt", "Activate")}
                </StatusBadge>
              ),
            },
            {
              header: tr("Phiên bản", "Version"),
              cell: (row) => (
                <code className="text-xs">
                  {row.previous_version && row.action !== "detach" ? `${row.previous_version} → ${row.version}` : row.version}
                </code>
              ),
            },
            { header: tr("Lý do", "Reason"), cell: (row) => row.reason ?? "—" },
            { header: tr("Thời điểm", "Time"), cell: (row) => new Date(row.created_at).toLocaleString(localeTag()) },
          ]}
        />
      </Card>
    </div>
  );
}
