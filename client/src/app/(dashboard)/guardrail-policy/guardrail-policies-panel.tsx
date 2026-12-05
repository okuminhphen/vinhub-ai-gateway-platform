"use client";

import { useState } from "react";
import { Card, DataTable, ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import { messageOf, type CatalogModel } from "@/lib/f03Api";
import {
  guardrailApi,
  type GuardrailActivation,
  type GuardrailPolicyList,
  type GuardrailPolicyStatus,
  type GuardrailPolicyVersion,
  type GuardrailPreset,
} from "@/lib/guardrailApi";
import { tr } from "@/lib/i18n";
import { GuardrailPolicyEditor } from "./guardrail-policy-editor";
import { GuardrailSimulator } from "./guardrail-simulator";

function GuardrailStatusBadge({ status }: { status: GuardrailPolicyStatus }) {
  if (status === "active") return <StatusBadge tone="green">{tr("Đang áp dụng", "Active")}</StatusBadge>;
  if (status === "superseded") return <StatusBadge tone="gray">{tr("Phiên bản cũ", "Superseded")}</StatusBadge>;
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
  refresh,
  close,
}: {
  policy: GuardrailPolicyVersion;
  appName: string;
  refresh: () => Promise<void>;
  close: () => void;
}) {
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const action: "activate" | "rollback" = policy.status === "superseded" ? "rollback" : "activate";
  const reasonValid = reason.trim().length >= 10;

  async function apply() {
    setBusy(true);
    setError("");
    try {
      await guardrailApi.activate(policy, reason.trim(), action);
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
          <h3 className="font-semibold">
            {policy.name} · <span className="text-[var(--muted)]">{appName}</span>
          </h3>
          <code className="text-xs text-[var(--muted)]">{policy.version}</code>
        </div>
        <button className={btnGhost} type="button" onClick={close}>
          {tr("Đóng", "Close")}
        </button>
      </div>

      <PostureSummary policy={policy} />

      <label className="grid gap-1 text-sm">
        {tr("Lý do áp dụng / khôi phục", "Activation / rollback reason")}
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
          disabled={busy || !reasonValid || policy.status === "active"}
          onChange={(e) => setConfirmed(e.target.checked)}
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
          disabled={busy || !confirmed || !reasonValid || policy.status === "active"}
          onClick={() => void apply()}
        >
          {busy
            ? tr("Đang xử lý…", "Applying…")
            : action === "rollback"
              ? tr("Khôi phục phiên bản", "Restore version")
              : tr("Kích hoạt phiên bản", "Activate version")}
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
  const [simulateTarget, setSimulateTarget] = useState<GuardrailPolicyVersion>();
  const [versions, setVersions] = useState<{ name: string; items: GuardrailPolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const nameOf = (appId: string) => appNames.get(appId) ?? appId;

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
      <Card>
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">{tr("Guardrail Policies đang áp dụng", "Active Guardrail Policies")}</h2>
            <p className="text-xs text-[var(--muted)]">
              {tr("Mỗi ứng dụng sở hữu 1 Guardrail Policy độc lập (PII, Prompt Injection, Egress, DLP, Output Guard).", "Each application enforces an isolated Guardrail Policy (PII, Prompt Injection, Egress, DLP, Output Guard).")}
            </p>
          </div>
          <button
            className={btnPrimary}
            type="button"
            onClick={() => {
              setActivateTarget(undefined);
              setSimulateTarget(undefined);
              setEdit(null);
            }}
          >
            {tr("Tạo Guardrail Policy", "Create Guardrail Policy")}
          </button>
        </div>

        <DataTable
          rows={policies.active_versions}
          rowKey={(row) => row.application_id}
          empty={tr("Chưa có ứng dụng nào kích hoạt Guardrail Policy.", "No application has an active Guardrail Policy yet.")}
          columns={[
            { header: tr("Ứng dụng", "Application"), cell: (row) => nameOf(row.application_id) },
            { header: tr("Phiên bản đang chạy", "Active version"), cell: (row) => <code>{row.version}</code> },
            {
              header: tr("Trạng thái", "Status"),
              cell: () => <StatusBadge tone="green">{tr("Đang bảo vệ", "Enforcing")}</StatusBadge>,
            },
          ]}
        />
      </Card>

      {edit !== undefined && (
        <GuardrailPolicyEditor
          existing={edit}
          existingPolicies={policies.items}
          presets={presets}
          models={models}
          apps={apps}
          onCancel={() => setEdit(undefined)}
          onSaved={async (saved) => {
            setEdit(undefined);
            await refresh();
            setActivateTarget(saved);
          }}
        />
      )}

      {activateTarget && (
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

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Danh sách Guardrail Policy theo ứng dụng", "Application Guardrail Policies")}</h2>
        <ErrorNote message={error} />
        <DataTable
          rows={policies.items}
          rowKey={(row) => row.id}
          empty={tr("Chưa có Guardrail Policy nào. Bấm “Tạo Guardrail Policy” để khởi tạo từ Preset chuẩn doanh nghiệp.", "No Guardrail Policies yet. Click “Create Guardrail Policy” to start from an Enterprise Preset.")}
          columns={[
            { header: tr("Ứng dụng", "Application"), cell: (row) => nameOf(row.application_id) },
            { header: tr("Tên policy", "Policy name"), cell: (row) => row.name },
            { header: tr("Phiên bản mới nhất", "Latest version"), cell: (row) => <code>{row.version}</code> },
            { header: tr("Cấu hình bảo vệ", "Protection posture"), cell: (row) => <PostureSummary policy={row} /> },
            { header: tr("Trạng thái", "Status"), cell: (row) => <GuardrailStatusBadge status={row.status} /> },
            {
              header: tr("Thao tác", "Actions"),
              cell: (row) => (
                <div className="flex flex-wrap gap-2">
                  <button
                    className={btnGhost}
                    type="button"
                    onClick={() => {
                      setActivateTarget(undefined);
                      setSimulateTarget(undefined);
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
                  {row.status !== "active" && (
                    <button
                      className={btnPrimary}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setSimulateTarget(undefined);
                        setActivateTarget(row);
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
              { header: tr("Cấu hình bảo vệ", "Posture"), cell: (row) => <PostureSummary policy={row} /> },
              { header: tr("Trạng thái", "Status"), cell: (row) => <GuardrailStatusBadge status={row.status} /> },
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
                    {row.status !== "active" && (
                      <button
                        className={btnGhost}
                        type="button"
                        onClick={() => {
                          setEdit(undefined);
                          setSimulateTarget(undefined);
                          setActivateTarget(row);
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
      )}

      <Card className="space-y-3">
        <h2 className="font-semibold">{tr("Lịch sử kích hoạt & khôi phục Guardrail", "Guardrail Activation & Rollback History")}</h2>
        <DataTable
          rows={history}
          rowKey={(row) => row.id}
          empty={tr("Chưa có lịch sử kích hoạt Guardrail.", "No guardrail activation history yet.")}
          columns={[
            { header: tr("Ứng dụng", "Application"), cell: (row) => nameOf(row.application_id) },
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
