"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useSessionUser } from "@/components/AppShell";
import { queryKeys } from "@/components/QueryProvider";
import { Card, ConfirmDialog, DataTable, EmptyState, ErrorNote, Modal, PageHeader, SegmentTabs, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import type { Application, Integration, KeyCreated, KeyMeta } from "@/lib/f02Api";
import { tr } from "@/lib/i18n";
import { curlWithKey } from "@/lib/integrationSample";

const msg = (e: unknown) => (e instanceof Error ? e.message : tr("Có lỗi xảy ra.", "Something went wrong."));
const fmt = (iso: string) => new Date(iso).toLocaleString("vi-VN");

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}

function CopyButton({ text, label }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      className={btnGhost}
      type="button"
      onClick={async () => {
        setDone(await copy(text));
        setTimeout(() => setDone(false), 1500);
      }}
    >
      {done ? tr("Đã sao chép", "Copied") : label ?? tr("Sao chép", "Copy")}
    </button>
  );
}

function CreateAppModal({ onClose, onCreated }: { onClose: () => void; onCreated: (a: Application) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      onCreated(await f02Api.createApp(name.trim(), description.trim() || null));
    } catch (err) {
      setError(msg(err));
      setBusy(false);
    }
  }

  return (
    <Modal title={tr("Tạo ứng dụng", "Create application")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm">
          {tr("Tên", "Name")}
          <input className={`${input} mt-1`} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-sm">
          {tr("Mô tả", "Description")}
          <input className={`${input} mt-1`} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2">
          <button type="button" className={btnGhost} onClick={onClose}>
            {tr("Hủy", "Cancel")}
          </button>
          <button type="submit" className={btnPrimary} disabled={busy || !name.trim()}>
            {busy ? tr("Đang tạo…", "Creating…") : tr("Tạo", "Create")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function GenerateKeyModal({
  appId,
  guide,
  onClose,
  onCreated,
  onShowIntegration,
}: {
  appId: string;
  guide: Integration | null;
  onClose: () => void;
  onCreated: () => void;
  onShowIntegration: () => void;
}) {
  const [name, setName] = useState("Development Key");
  const [created, setCreated] = useState<KeyCreated | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      setCreated(await f02Api.createKey(appId, name.trim()));
      onCreated();
    } catch (err) {
      setError(msg(err));
    }
    setBusy(false);
  }

  if (created) {
    const firstRequest = guide ? curlWithKey(guide.sample_curl, guide.sample_key, created.key) : null;
    return (
      <Modal title={tr("Đã tạo key", "Key created")}>
        <p className="mb-2 rounded-md bg-[var(--review)] p-3 text-sm">
          {tr("Đây là lần", "This is the")}{" "}<strong>{tr("duy nhất", "only time")}</strong>{" "}{tr("bạn thấy key đầy đủ. Hãy sao chép và lưu ở nơi an toàn. Nếu mất, hãy tạo key mới.", "you will see the full key. Copy it and store it safely. If you lose it, create a new key.")}{" "}
        </p>
        <code className="block break-all rounded-md border border-[var(--line)] bg-[var(--canvas)] p-3 text-sm" data-testid="new-key">
          {created.key}
        </code>
        <div className="mt-2 flex justify-end">
          <CopyButton text={created.key} label={tr("Sao chép key", "Copy key")} />
        </div>
        {firstRequest && (
          <div className="mt-4 space-y-2">
            <p className="text-sm font-medium">{tr("Chạy thử request đầu tiên", "Send your first request")}</p>
            <p className="text-xs text-[var(--muted)]">
              {tr("Lệnh dưới đã điền sẵn key vừa tạo. Dán vào terminal để gọi Gateway với model=auto.", "The command below already contains the new key. Paste it into a terminal to call the Gateway with model=auto.")}
            </p>
            <pre className="max-h-40 overflow-auto rounded-md border border-[var(--line)] bg-[var(--canvas)] p-3 text-xs" data-testid="first-request">{firstRequest}</pre>
          </div>
        )}
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          {firstRequest && <CopyButton text={firstRequest} label={tr("Sao chép lệnh chạy thử", "Copy test command")} />}
          <button type="button" className={btnGhost} onClick={onShowIntegration}>
            {tr("Xem hướng dẫn tích hợp", "Open integration guide")}
          </button>
          <button type="button" className={btnPrimary} onClick={onClose}>
            {tr("Xong", "Done")}
          </button>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title={tr("Tạo Gateway key", "Generate Gateway key")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm">
          {tr("Tên key", "Key name")}
          <input className={`${input} mt-1`} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2">
          <button type="button" className={btnGhost} onClick={onClose}>
            {tr("Hủy", "Cancel")}
          </button>
          <button type="submit" className={btnPrimary} disabled={busy || !name.trim()}>
            {busy ? tr("Đang tạo…", "Generating…") : tr("Tạo key", "Generate")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function AppDetail({ app, onChanged }: { app: Application; onChanged: (a: Application) => void }) {
  const [tab, setTab] = useState<"keys" | "integration">("keys");
  const isAdmin = useSessionUser()?.role === "platform_admin";
  const [keys, setKeys] = useState<KeyMeta[]>([]);
  const [guide, setGuide] = useState<Integration | null>(null);
  const [error, setError] = useState("");
  const [generating, setGenerating] = useState(false);
  const [revoking, setRevoking] = useState<KeyMeta | null>(null);
  const [confirmingEgress, setConfirmingEgress] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [k, g] = await Promise.all([f02Api.listKeys(app.id), f02Api.integration(app.id)]);
      setKeys(k);
      setGuide(g);
      setError("");
    } catch (e) {
      setError(msg(e));
    }
  }, [app.id]);

  useEffect(() => {
    let live = true;
    Promise.all([f02Api.listKeys(app.id), f02Api.integration(app.id)])
      .then(([k, g]) => {
        if (!live) return;
        setKeys(k);
        setGuide(g);
      })
      .catch((e) => live && setError(msg(e)));
    return () => {
      live = false;
    };
  }, [app.id]);

  async function toggleStatus() {
    setBusy(true);
    try {
      onChanged(await f02Api.updateApp(app.id, { status: app.status === "active" ? "disabled" : "active" }));
    } catch (e) {
      setError(msg(e));
    }
    setBusy(false);
  }

  async function toggleEgress() {
    setBusy(true);
    try {
      onChanged(await f02Api.updateApp(app.id, { allow_external_egress: !app.allow_external_egress }));
      setConfirmingEgress(false);
    } catch (e) {
      setError(msg(e));
    }
    setBusy(false);
  }

  async function revoke(key: KeyMeta) {
    setBusy(true);
    try {
      await f02Api.revokeKey(key.id);
      setRevoking(null);
      await load();
    } catch (e) {
      setError(msg(e));
    }
    setBusy(false);
  }

  return (
    <Card className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-lg font-semibold">{app.name}</h2>
            <StatusBadge tone={app.allow_external_egress ? "green" : "gray"}>
              {app.allow_external_egress ? tr("Gửi ra provider ngoài: Bật", "External egress: Enabled") : tr("Gửi ra provider ngoài: Tắt", "External egress: Disabled")}
            </StatusBadge>
          </div>
          <p className="text-sm text-[var(--muted)]">{app.description || tr("Chưa có mô tả", "No description")}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link className={btnPrimary} href={{ pathname: "/playground", query: { application_id: app.id } }}>
            {tr("Thử trong Playground", "Try in Playground")}
          </Link>
          {isAdmin && (
            <button className={btnGhost} onClick={() => setConfirmingEgress(true)} disabled={busy}>
              {app.allow_external_egress ? tr("Tắt gửi ra ngoài", "Disable egress") : tr("Bật gửi ra ngoài", "Enable egress")}
            </button>
          )}
          <button className={btnGhost} onClick={toggleStatus} disabled={busy}>
            {app.status === "active" ? tr("Tắt ứng dụng", "Disable app") : tr("Bật ứng dụng", "Enable app")}
          </button>
        </div>
      </div>
      <ErrorNote message={error} />

      <SegmentTabs label={app.name} value={tab} onChange={setTab} options={[
        { id: "keys", label: `API Keys · ${keys.filter((k) => !k.revoked_at).length}` },
        { id: "integration", label: tr("Tích hợp", "Integration") },
      ]} />

      {tab === "keys" && <div>
        <div className="mb-3 flex items-center justify-between gap-3">
          <p className="text-sm text-[var(--muted)]">{tr("Key đầy đủ chỉ hiển thị một lần ngay sau khi tạo.", "The full key is shown only once, right after creation.")}</p>
          <button className={`${btnPrimary} shrink-0 whitespace-nowrap`} onClick={() => setGenerating(true)}>
            {tr("+ Tạo key", "+ Generate Key")}
          </button>
        </div>
        <DataTable
          rows={keys}
          rowKey={(k) => k.id}
          empty={tr("Chưa có key nào. Bấm + Tạo key để tạo.", "No keys yet. Press + Generate Key to create one.")}
          columns={[
            { header: tr("Tên", "Name"), cell: (k) => k.name },
            { header: tr("Tiền tố", "Prefix"), cell: (k) => <code>{k.prefix}…</code> },
            { header: tr("Ngày tạo", "Created"), cell: (k) => fmt(k.created_at) },
            {
              header: tr("Trạng thái", "Status"),
              cell: (k) => (k.revoked_at ? <StatusBadge tone="red">{tr("Đã thu hồi", "Revoked")}</StatusBadge> : <StatusBadge tone="green">{tr("Đang dùng", "Active")}</StatusBadge>),
            },
            {
              header: tr("Thao tác", "Action"),
              cell: (k) =>
                k.revoked_at ? null : (
                  <button className="text-sm text-[var(--error)] underline" onClick={() => setRevoking(k)}>
                    {tr("Thu hồi", "Revoke")}
                  </button>
                ),
            },
          ]}
        />
      </div>}

      {tab === "integration" && !guide && <p className="text-sm text-[var(--muted)]" role="status">{tr("Đang tải…", "Loading…")}</p>}
      {tab === "integration" && guide && (
        <div>
          <p className="text-sm">
            Gateway endpoint: <code className="break-all">POST {guide.gateway_endpoint}</code>
          </p>
          <p className="mb-2 text-sm text-[var(--muted)]">{guide.auth}</p>
          <p className="mb-2 text-sm">
            {tr("Thay", "Replace")} <code>{guide.sample_key}</code> {tr("bằng Gateway key của bạn rồi chạy lệnh trong terminal.", "with your Gateway key, then run the command in a terminal.")}
          </p>
          <pre className="overflow-x-auto rounded-md border border-[var(--line)] bg-[var(--canvas)] p-3 text-xs">{guide.sample_curl}</pre>
          <div className="mt-2">
            <CopyButton text={guide.sample_curl} label={tr("Sao chép lệnh curl mẫu", "Copy sample curl")} />
          </div>
          <p className="mt-2 text-sm text-[var(--muted)]">
            {tr(
              "Gateway chưa hỗ trợ streaming, tool calling, định dạng phản hồi ngoài text hoặc nội dung tin nhắn dạng mảng.",
              "Gateway does not yet support streaming, tool calling, non-text response formats, or message content arrays.",
            )}
          </p>
        </div>
      )}

      {generating && (
        <GenerateKeyModal
          appId={app.id}
          guide={guide}
          onClose={() => setGenerating(false)}
          onCreated={() => void load()}
          onShowIntegration={() => {
            setGenerating(false);
            setTab("integration");
          }}
        />
      )}
      {confirmingEgress && (
        <ConfirmDialog
          title={app.allow_external_egress ? tr("Tắt gửi ra provider ngoài?", "Disable external egress?") : tr("Bật gửi ra provider ngoài?", "Enable external egress?")}
          message={
            app.allow_external_egress
              ? tr(`Các request của app "${app.name}" sẽ không còn được gửi tới nhà cung cấp LLM bên ngoài. Thao tác này được ghi nhận vào nhật ký kiểm toán.`, `Requests from app "${app.name}" will no longer be sent to external LLM providers. This action is recorded in the audit log.`)
              : tr(`Dữ liệu (đã che PII) của app "${app.name}" sẽ được gửi tới nhà cung cấp LLM bên ngoài. Thao tác này được ghi nhận vào nhật ký kiểm toán.`, `Data (PII masked) from app "${app.name}" will be sent to external LLM providers. This action is recorded in the audit log.`)
          }
          confirmLabel={app.allow_external_egress ? tr("Tắt gửi ra ngoài", "Disable egress") : tr("Bật gửi ra ngoài", "Enable egress")}
          busy={busy}
          onConfirm={() => void toggleEgress()}
          onCancel={() => setConfirmingEgress(false)}
        />
      )}
      {revoking && (
        <ConfirmDialog
          title={tr("Thu hồi key?", "Revoke key?")}
          message={tr(`Key "${revoking.name}" (${revoking.prefix}…) sẽ bị chặn ngay và không thể khôi phục.`, `Key "${revoking.name}" (${revoking.prefix}…) will be blocked immediately and cannot be restored.`)}
          confirmLabel={tr("Thu hồi", "Revoke")}
          busy={busy}
          onConfirm={() => void revoke(revoking)}
          onCancel={() => setRevoking(null)}
        />
      )}
    </Card>
  );
}

export default function ApplicationsPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string>();
  const [search, setSearch] = useState("");
  const [creating, setCreating] = useState(false);

  const appsQuery = useQuery({
    queryKey: queryKeys.apps(),
    queryFn: () => f02Api.listApps(),
  });

  const apps = appsQuery.data ?? null;
  const error = appsQuery.error ? msg(appsQuery.error) : "";
  const query = search.trim().toLowerCase();
  const visibleApps = apps
    ? query
      ? apps.filter((a) => a.name.toLowerCase().includes(query) || a.id.toLowerCase().includes(query))
      : apps
    : null;

  const selected = apps?.find((a) => a.id === selectedId) ?? visibleApps?.[0] ?? apps?.[0];

  return (
    <div className="space-y-4">
      <PageHeader title={tr("Ứng dụng & API key", "Applications & API Keys")} subtitle={tr("Quản lý ứng dụng và Gateway key của bạn.", "Manage your applications and Gateway keys.")}>
        <button className={btnPrimary} onClick={() => setCreating(true)}>{tr("+ Tạo ứng dụng", "+ Create App")}</button>
      </PageHeader>
      <ErrorNote message={error} />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-[280px_minmax(0,1fr)]">
        <section aria-label={tr("Danh sách ứng dụng", "Applications")} className="overflow-hidden rounded-xl border border-[var(--line)] bg-[var(--surface)]">
          <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-3 text-sm">
            <span className="font-semibold">{tr("Ứng dụng", "Applications")}</span>
            <span className="text-[var(--muted)]">{visibleApps?.length ?? 0}</span>
          </div>
          {apps && apps.length > 0 && (
            <div className="border-b border-[var(--line)] p-2">
              <input
                type="search"
                className="w-full rounded-md border border-[var(--field-border)] bg-[var(--canvas)] px-2.5 py-1.5 text-xs text-[var(--ink)]"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={tr("Tìm ứng dụng…", "Filter applications…")}
                aria-label={tr("Tìm ứng dụng", "Filter applications")}
              />
            </div>
          )}
          {visibleApps === null ? (
            <p className="p-4 text-sm text-[var(--muted)]" role="status">{tr("Đang tải…", "Loading…")}</p>
          ) : visibleApps.length === 0 ? (
            <EmptyState>{apps?.length ? tr("Không tìm thấy ứng dụng khớp bộ lọc.", "No applications match the filter.") : tr("Chưa có ứng dụng nào. Bấm + Tạo ứng dụng để bắt đầu.", "No applications yet. Press + Create App to start.")}</EmptyState>
          ) : (
            <ul className="max-h-[60dvh] overflow-y-auto p-2">
              {visibleApps.map((a) => (
                <li key={a.id}>
                  <button type="button" onClick={() => setSelectedId(a.id)} aria-pressed={a.id === selected?.id}
                    className={`flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2.5 text-left text-sm ${a.id === selected?.id ? "bg-[var(--brand-soft)] text-[var(--brand)]" : "hover:bg-[var(--soft)]"}`}>
                    <span className="min-w-0">
                      <span className="block truncate font-medium">{a.name}</span>
                      <span className="block text-xs text-[var(--muted)]">{fmt(a.created_at)}</span>
                    </span>
                    <StatusBadge tone={a.status === "active" ? "green" : "gray"}>{a.status === "active" ? tr("Đang chạy", "active") : tr("Đã tắt", "disabled")}</StatusBadge>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
        {selected ? (
          <AppDetail
            key={selected.id}
            app={selected}
            onChanged={(u) => {
              queryClient.setQueryData<Application[]>(queryKeys.apps(), (cur) =>
                cur ? cur.map((a) => (a.id === u.id ? u : a)) : cur,
              );
            }}
          />
        ) : apps?.length ? (
          <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)]"><EmptyState>{tr("Chọn một ứng dụng ở bên trái để xem key và cấu hình.", "Pick an application on the left to see its keys and settings.")}</EmptyState></section>
        ) : null}
      </div>
      {creating && (
        <CreateAppModal
          onClose={() => setCreating(false)}
          onCreated={(a) => {
            queryClient.setQueryData<Application[]>(queryKeys.apps(), (cur) => [...(cur ?? []), a]);
            void queryClient.invalidateQueries({ queryKey: queryKeys.apps() });
            setSelectedId(a.id);
            setCreating(false);
          }}
        />
      )}
    </div>
  );
}
