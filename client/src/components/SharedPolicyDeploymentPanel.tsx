"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Card, ErrorNote, btnGhost, btnPrimary, input } from "@/components/ui";
import type { Application } from "@/lib/f02Api";
import { messageOf, type ActivePolicyAssignment } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { AUDIT_REASON_MIN_CHARS, auditReasonHint, isAuditReasonValid } from "@/lib/auditReason";

export function SharedPolicyDeploymentPanel({ policy, apps, assignments, deploy, onClose }: {
  policy: { name: string; version: string; published_at: string | null };
  apps: Application[];
  assignments: ActivePolicyAssignment[];
  deploy: (appIds: string[], reason: string) => Promise<void>;
  onClose: () => void;
}) {
  const heading = useRef<HTMLHeadingElement>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const currentVersions = new Map(assignments.map(({ application_id, version }) => [application_id, version]));
  const canSubmit = confirmed && isAuditReasonValid(reason) && selected.length <= 100
    && (selected.length > 0 || !policy.published_at);
  useEffect(() => {
    heading.current?.focus();
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !canSubmit) return;
    setBusy(true);
    setError("");
    try {
      await deploy(selected, reason.trim());
      onClose();
    } catch (failure) {
      setError(messageOf(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 ref={heading} tabIndex={-1} className="font-semibold">{policy.name} · <code className="text-xs">{policy.version}</code></h3>
        <button className={btnGhost} type="button" disabled={busy} onClick={onClose}>{tr("Đóng", "Close")}</button>
      </div>
      <form onSubmit={submit} className="space-y-4">
        <fieldset disabled={busy} className="space-y-4">
          <fieldset className="space-y-2">
            <legend className="text-sm font-medium">{tr("Ứng dụng áp dụng", "Applications to assign")}</legend>
            {!policy.published_at && <p className="text-xs text-[var(--muted)]">
              {tr("Bỏ trống để chỉ công bố phiên bản.", "Leave empty to publish the version only.")}
            </p>}
            {apps.length === 0 ? <p className="text-sm text-[var(--muted)]">
              {tr("Chưa có ứng dụng.", "No applications yet.")}
            </p> : <ul className="max-h-56 space-y-1 overflow-y-auto rounded-md border border-[var(--line)] p-2">
              {apps.map((app) => {
                const current = currentVersions.get(app.id);
                const bound = current === policy.version;
                return <li key={app.id}>
                  <label className="flex items-center gap-2 rounded px-2 py-1.5 text-sm">
                    <input type="checkbox" checked={bound || selected.includes(app.id)} disabled={bound}
                      onChange={(event) => {
                        const checked = event.target.checked;
                        setSelected((ids) => checked ? [...ids, app.id] : ids.filter((id) => id !== app.id));
                        setConfirmed(false);
                      }} />
                    <span className="min-w-0 flex-1 break-words">{app.name}</span>
                    {current && <code className="text-xs text-[var(--muted)]">{current}</code>}
                  </label>
                </li>;
              })}
            </ul>}
            {selected.length > 100 && <ErrorNote message={tr("Chọn tối đa 100 ứng dụng mỗi lần.", "Select at most 100 applications per operation.")} />}
          </fieldset>
          <label className="grid gap-1 text-sm">
            {tr("Lý do áp dụng", "Reason")}
            <textarea className={input} rows={2} minLength={AUDIT_REASON_MIN_CHARS} maxLength={500} required value={reason}
              onChange={(event) => { setReason(event.target.value); setConfirmed(false); }} />
            <span className="text-xs text-[var(--muted)]">{auditReasonHint()}</span>
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
            {tr("Xác nhận phiên bản", "Confirm version")} {policy.version}
          </label>
        </fieldset>
        <ErrorNote message={error} />
        <div className="flex justify-end">
          <button className={btnPrimary} type="submit" disabled={busy || !canSubmit}>
            {selected.length > 0 ? tr("Áp dụng cho app đã chọn", "Apply to selected apps") : tr("Công bố phiên bản", "Publish version")}
          </button>
        </div>
      </form>
    </Card>
  );
}
