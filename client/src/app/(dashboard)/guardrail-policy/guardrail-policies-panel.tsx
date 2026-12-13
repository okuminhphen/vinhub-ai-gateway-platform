"use client";

import { useEffect, useRef, useState } from "react";
import { Card, DataTable, ErrorNote, SegmentTabs, SlideOverDrawer, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { SharedPolicyDeploymentPanel } from "@/components/SharedPolicyDeploymentPanel";
import { AUDIT_REASON_MIN_CHARS, auditReasonHint, isAuditReasonValid } from "@/lib/auditReason";
import type { Application } from "@/lib/f02Api";
import { messageOf, type CatalogModel } from "@/lib/f03Api";
import {
  guardrailApi,
  type GuardrailActivation,
  type GuardrailPolicyList,
  type GuardrailPolicyVersion,
  type GuardrailPreset,
} from "@/lib/guardrailApi";
import { tr } from "@/lib/i18n";
import { PoliciesHeader } from "../policies/policies-layout";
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
  const reasonValid = isAuditReasonValid(reason);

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
    <div className="space-y-4">
      <div className="rounded-xl border border-[var(--line)] bg-[var(--surface-subtle)] p-3.5">
        <h3 ref={heading} tabIndex={-1} className="font-semibold">
          {policy.name} · <span className="text-[var(--muted)]">{appName}</span>
        </h3>
        <code className="text-xs text-[var(--muted)]">{version}</code>
        {!detach && <div className="mt-2"><PostureSummary policy={policy} /></div>}
      </div>

      <label className="grid gap-1 text-sm font-medium">
        {tr("Lý do thay đổi", "Reason for change")}
        <textarea
          className={input}
          rows={2}
          minLength={AUDIT_REASON_MIN_CHARS}
          maxLength={500}
          value={reason}
          placeholder={auditReasonHint()}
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
        <span>{tr("Xác nhận", "Confirm")} · {actionLabel} · <code>{version}</code> · <strong>{appName}</strong></span>
      </label>

      <ErrorNote message={error} />

      <div className="flex justify-end gap-2 border-t border-[var(--line)] pt-3">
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
    </div>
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
  const [subTab, setSubTab] = useState<"library" | "history">("library");
  const [edit, setEdit] = useState<GuardrailPolicyVersion | null | undefined>();
  const [activateTarget, setActivateTarget] = useState<GuardrailPolicyVersion>();
  const [detachTarget, setDetachTarget] = useState<GuardrailPolicyList["active_versions"][number]>();
  const [simulateTarget, setSimulateTarget] = useState<GuardrailPolicyVersion>();
  const [manageAppsPolicy, setManageAppsPolicy] = useState<GuardrailPolicyVersion>();
  const [versions, setVersions] = useState<{ policyId: string; name: string; items: GuardrailPolicyVersion[] }>();
  const [loadingVersions, setLoadingVersions] = useState(false);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");

  const appNames = new Map(apps.map((app) => [app.id, app.name]));
  const policyById = new Map(policies.items.map((policy) => [policy.id, policy]));
  const detachPolicy = detachTarget && policyById.get(detachTarget.policy_id);
  const nameOf = (appId: string | null) => appId ? appNames.get(appId) ?? appId : tr("Dùng chung", "Shared");
  const query = search.trim().toLowerCase();
  const filteredPolicies = query
    ? policies.items.filter(
        (p) =>
          p.name.toLowerCase().includes(query) ||
          p.version.toLowerCase().includes(query) ||
          (p.description ?? "").toLowerCase().includes(query),
      )
    : policies.items;

  async function showVersions(policy: GuardrailPolicyVersion) {
    setLoadingVersions(true);
    setError("");
    try {
      const res = await guardrailApi.versions(policy.id);
      setVersions({ policyId: policy.id, name: policy.name, items: res.items });
    } catch (err) {
      setError(messageOf(err));
    } finally {
      setLoadingVersions(false);
    }
  }

  return (
    <div className="space-y-4">
      <PoliciesHeader
        tab="guardrail"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {policies.items.length > 0 && (
              <input
                type="search"
                className="h-[34px] w-56 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs text-[var(--ink)]"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={tr("Tìm Guardrail Policy…", "Search Guardrail Policies…")}
                aria-label={tr("Tìm Guardrail Policy", "Search Guardrail Policies")}
              />
            )}
            <button
              className={btnPrimary}
              type="button"
              onClick={() => {
                setActivateTarget(undefined);
                setSimulateTarget(undefined);
                setDetachTarget(undefined);
                setVersions(undefined);
                setManageAppsPolicy(undefined);
                setEdit(null);
              }}
            >
              + {tr("Tạo policy", "Create policy")}
            </button>
          </div>
        }
      />

      <SegmentTabs
        label={tr("Chế độ xem Guardrail Policy", "Guardrail Policy sections")}
        value={subTab}
        onChange={setSubTab}
        options={[
          { id: "library", label: `${tr("Thư viện Guardrail", "Policy Library")} · ${policies.items.length}` },
          { id: "history", label: `${tr("Lịch sử áp dụng", "Assignment History")} · ${history.length}` },
        ]}
      />

      <ErrorNote message={error} />

      {subTab === "library" ? (
        <Card className="overflow-hidden p-0">
          <DataTable
            rows={filteredPolicies}
            rowKey={(row) => row.id}
            pageSize={8}
            empty={tr("Chưa có Guardrail Policy.", "No Guardrail Policies yet.")}
            columns={[
              {
                header: "Guardrail Policy",
                cell: (row) => (
                  <div>
                    <div className="font-semibold text-[var(--ink)]">{row.name}</div>
                    {row.description && <div className="max-w-xs truncate text-[11px] text-[var(--muted)]">{row.description}</div>}
                  </div>
                ),
              },
              {
                header: tr("Phiên bản & Trạng thái", "Version & Status"),
                cell: (row) => (
                  <div className="flex items-center gap-1.5">
                    <code className="font-mono text-xs">{row.version}</code>
                    <GuardrailStatusBadge policy={row} />
                  </div>
                ),
              },
              {
                header: tr("Cấu hình bảo vệ", "Protection Posture"),
                cell: (row) => <PostureSummary policy={row} />,
              },
              {
                header: tr("Ứng dụng", "Applied Apps"),
                cell: (row) => {
                  const assignments = policies.active_versions.filter((item) => item.policy_id === row.id);
                  if (!assignments.length) return <span className="text-xs text-[var(--muted)]">0 apps</span>;
                  return (
                    <button
                      type="button"
                      className="cursor-pointer"
                      onClick={() => setManageAppsPolicy(row)}
                    >
                      <StatusBadge tone="brand">
                        {assignments.length} {assignments.length === 1 ? "app" : "apps"}
                      </StatusBadge>
                    </button>
                  );
                },
              },
              {
                header: tr("Thao tác", "Actions"),
                className: "text-right",
                cell: (row) => (
                  <div className="inline-flex items-center justify-end gap-1.5">
                    <button
                      className={`${btnGhost} h-7 px-2.5 text-xs`}
                      type="button"
                      onClick={() => {
                        setEdit(undefined);
                        setActivateTarget(undefined);
                        setDetachTarget(undefined);
                        setVersions(undefined);
                        setSimulateTarget(row);
                      }}
                    >
                      {tr("Kiểm thử", "Simulate")}
                    </button>
                    <button
                      className={`${btnGhost} h-7 px-2.5 text-xs`}
                      type="button"
                      onClick={() => {
                        setActivateTarget(undefined);
                        setSimulateTarget(undefined);
                        setDetachTarget(undefined);
                        setVersions(undefined);
                        setEdit(row);
                      }}
                    >
                      {tr("Phiên bản mới", "New version")}
                    </button>
                    <button
                      className={`${btnGhost} h-7 px-2.5 text-xs`}
                      type="button"
                      disabled={loadingVersions}
                      onClick={() => void showVersions(row)}
                    >
                      {tr("Lịch sử bản", "Versions")}
                    </button>
                    {(row.scope === "shared" || row.status !== "active") && (
                      <button
                        className={`${btnPrimary} h-7 px-2.5 text-xs`}
                        type="button"
                        onClick={() => {
                          setEdit(undefined);
                          setSimulateTarget(undefined);
                          setDetachTarget(undefined);
                          setVersions(undefined);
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
      ) : (
        <Card className="overflow-hidden p-0">
          <DataTable
            rows={history}
            rowKey={(row) => row.id}
            pageSize={10}
            empty={tr("Chưa có lịch sử kích hoạt Guardrail.", "No guardrail activation history yet.")}
            columns={[
              { header: tr("Ứng dụng", "Application"), cell: (row) => <span className="font-medium">{nameOf(row.application_id)}</span> },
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
                  <code className="font-mono text-xs">
                    {row.previous_version && row.action !== "detach" ? `${row.previous_version} → ${row.version}` : row.version}
                  </code>
                ),
              },
              { header: tr("Lý do", "Reason"), cell: (row) => <span className="text-xs text-[var(--muted)]">{row.reason ?? "—"}</span> },
              { header: tr("Thời điểm", "Time"), cell: (row) => <span className="text-xs text-[var(--muted)] tabular-nums">{new Date(row.created_at).toLocaleString()}</span> },
            ]}
          />
        </Card>
      )}

      {manageAppsPolicy && (
        <SlideOverDrawer
          title={`${manageAppsPolicy.name} · ${tr("Ứng dụng đang gắn", "Attached applications")}`}
          subtitle={tr("Gỡ từng guardrail policy khỏi ứng dụng cụ thể", "Detach this guardrail policy from individual applications")}
          onClose={() => setManageAppsPolicy(undefined)}
        >
          <ul className="divide-y divide-[var(--line)] rounded-xl border border-[var(--line)] text-sm">
            {policies.active_versions
              .filter((item) => item.policy_id === manageAppsPolicy.id)
              .map((assignment) => (
                <li key={`${assignment.application_id}:${assignment.version}`} className="flex items-center justify-between gap-3 px-4 py-3">
                  <div>
                    <div className="font-medium">{nameOf(assignment.application_id)}</div>
                    <code className="font-mono text-xs text-[var(--muted)]">{assignment.version}</code>
                  </div>
                  <button
                    className={`${btnGhost} h-8 text-xs text-[var(--error)]`}
                    type="button"
                    onClick={() => {
                      setManageAppsPolicy(undefined);
                      setDetachTarget(assignment);
                    }}
                  >
                    {tr("Gỡ policy", "Detach policy")}
                  </button>
                </li>
              ))}
          </ul>
        </SlideOverDrawer>
      )}

      {detachTarget && detachPolicy && (
        <SlideOverDrawer
          title={tr("Gỡ Guardrail Policy", "Detach Guardrail Policy")}
          subtitle={`${detachPolicy.name} · ${nameOf(detachTarget.application_id)}`}
          onClose={() => setDetachTarget(undefined)}
        >
          <ActivateGuardrailPanel
            key={`${detachTarget.application_id}:${detachTarget.version}`}
            policy={detachPolicy}
            appName={nameOf(detachTarget.application_id)}
            detach={detachTarget}
            refresh={refresh}
            close={() => setDetachTarget(undefined)}
          />
        </SlideOverDrawer>
      )}

      {edit !== undefined && (
        <SlideOverDrawer
          title={edit ? tr("Tạo phiên bản Guardrail mới", "Create new Guardrail version") : tr("Tạo Guardrail Policy mới", "Create Guardrail Policy")}
          subtitle={edit ? `${edit.name} (${edit.version})` : tr("Cấu hình PII masking, prompt injection, egress và DLP", "Configure PII masking, prompt injection, egress and DLP")}
          size="xl"
          onClose={() => setEdit(undefined)}
        >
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
        </SlideOverDrawer>
      )}

      {activateTarget && (
        <SlideOverDrawer
          title={activateTarget.name}
          subtitle={`${activateTarget.version} · ${activateTarget.scope === "shared" ? tr("Áp dụng cho ứng dụng", "Deploy to applications") : tr("Xác nhận thay đổi", "Confirm change")}`}
          headerBadge={<GuardrailStatusBadge policy={activateTarget} />}
          size="lg"
          onClose={() => setActivateTarget(undefined)}
        >
          {activateTarget.scope === "shared" ? (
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
          ) : (
            <ActivateGuardrailPanel
              policy={activateTarget}
              appName={nameOf(activateTarget.application_id)}
              refresh={refresh}
              close={() => setActivateTarget(undefined)}
            />
          )}
        </SlideOverDrawer>
      )}

      {simulateTarget && (
        <SlideOverDrawer
          title={`${tr("Kiểm thử Guardrail", "Simulate Guardrail")} · ${simulateTarget.name}`}
          subtitle={simulateTarget.version}
          size="lg"
          onClose={() => setSimulateTarget(undefined)}
        >
          <GuardrailSimulator
            policy={simulateTarget}
            appName={nameOf(simulateTarget.application_id)}
            close={() => setSimulateTarget(undefined)}
          />
        </SlideOverDrawer>
      )}

      {versions && (
        <SlideOverDrawer
          title={`${tr("Phiên bản của", "Versions of")} ${versions.name}`}
          subtitle={tr("Kiểm thử, khôi phục hoặc áp dụng phiên bản", "Simulate, restore or deploy versions")}
          size="xl"
          onClose={() => setVersions(undefined)}
        >
          <DataTable
            rows={versions.items}
            rowKey={(row) => row.version}
            pageSize={6}
            empty={tr("Chưa có phiên bản.", "No versions.")}
            columns={[
              { header: tr("Phiên bản", "Version"), cell: (row) => <code className="font-mono text-xs">{row.version}</code> },
              { header: tr("Cấu hình bảo vệ", "Posture"), cell: (row) => <PostureSummary policy={row} /> },
              { header: tr("Trạng thái", "Status"), cell: (row) => <GuardrailStatusBadge policy={row} /> },
              {
                header: tr("App đang dùng", "Apps"),
                cell: (row) => policies.active_versions.filter((item) => item.version === row.version).length,
              },
              {
                header: tr("Thao tác", "Actions"),
                className: "text-right",
                cell: (row) => (
                  <div className="inline-flex flex-wrap gap-1.5">
                    <button
                      className={`${btnGhost} h-7 px-2 text-xs`}
                      type="button"
                      onClick={() => {
                        setVersions(undefined);
                        setEdit(undefined);
                        setActivateTarget(undefined);
                        setDetachTarget(undefined);
                        setSimulateTarget(row);
                      }}
                    >
                      {tr("Kiểm thử", "Simulate")}
                    </button>
                    {(row.scope === "shared" || row.status !== "active") && (
                      <button
                        className={`${btnPrimary} h-7 px-2 text-xs`}
                        type="button"
                        onClick={() => {
                          setVersions(undefined);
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
                  </div>
                ),
              },
            ]}
          />
        </SlideOverDrawer>
      )}
    </div>
  );
}
