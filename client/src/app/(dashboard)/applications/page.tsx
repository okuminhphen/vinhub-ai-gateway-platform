"use client";

import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { useSessionUser } from "@/components/AppShell";
import { Icon } from "@/components/icons";
import { queryKeys } from "@/components/QueryProvider";
import { Card, ConfirmDialog, DataTable, EmptyState, ErrorNote, FilterToolbar, Modal, PageHeader, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import type { Application, Integration, KeyCreated, KeyMeta } from "@/lib/f02Api";
import { tr } from "@/lib/i18n";
import { curlWithKey } from "@/lib/integrationSample";

const msg = (e: unknown) => (e instanceof Error ? e.message : tr("Có lỗi xảy ra.", "Something went wrong."));
const fmt = (iso: string) => new Date(iso).toLocaleDateString("vi-VN");
const fmtDateTime = (iso: string) => new Date(iso).toLocaleString("vi-VN");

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
      className={`${btnGhost} h-8 text-xs`}
      type="button"
      onClick={async () => {
        setDone(await copy(text));
        setTimeout(() => setDone(false), 1500);
      }}
    >
      <Icon name={done ? "check" : "copy"} className="h-3.5 w-3.5" />
      <span>{done ? tr("Đã sao chép", "Copied") : label ?? tr("Sao chép", "Copy")}</span>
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
    <Modal title={tr("Tạo ứng dụng", "Create application")} subtitle={tr("Tạo ứng dụng mới để cấp Gateway API key", "Create a new application for Gateway API keys")} onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <label className="block text-sm font-medium">
          {tr("Tên", "Name")}
          <input className={`${input} mt-1`} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="block text-sm font-medium">
          {tr("Mô tả", "Description")}
          <input className={`${input} mt-1`} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} />
        </label>
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2 pt-2">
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
        <p className="mb-3 rounded-lg border border-[var(--review-edge)] bg-[var(--review)] p-3 text-sm">
          {tr("Đây là lần", "This is the")}{" "}<strong>{tr("duy nhất", "only time")}</strong>{" "}
          {tr("bạn thấy key đầy đủ. Hãy sao chép và lưu ở nơi an toàn. Nếu mất, hãy tạo key mới.", "you will see the full key. Copy it and store it safely. If you lose it, create a new key.")}
        </p>
        <code className="block break-all rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3 font-mono text-xs" data-testid="new-key">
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
        <label className="block text-sm font-medium">
          {tr("Tên key", "Key name")}
          <input className={`${input} mt-1`} required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <ErrorNote message={error} />
        <div className="flex justify-end gap-2 pt-2">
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
  const [snippetLang, setSnippetLang] = useState<"curl" | "python" | "javascript">("curl");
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

  const baseUrl = guide ? guide.gateway_endpoint.replace(/\/chat\/completions$/, "") : "";
  const snippets = guide
    ? {
        curl: guide.sample_curl,
        python: `from openai import OpenAI\n\nclient = OpenAI(\n    base_url="${baseUrl}",\n    api_key="${guide.sample_key}",\n)\nres = client.chat.completions.create(\n    model="auto",\n    messages=[{"role": "user", "content": "Hello"}],\n)\nprint(res.choices[0].message.content)`,
        javascript: `import OpenAI from "openai";\n\nconst client = new OpenAI({\n  baseURL: "${baseUrl}",\n  apiKey: "${guide.sample_key}",\n});\nconst res = await client.chat.completions.create({\n  model: "auto",\n  messages: [{ role: "user", content: "Hello" }],\n});\nconsole.log(res.choices[0].message.content);`,
      }
    : null;

  return (
    <div className="space-y-4">
      <ErrorNote message={error} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* Left: API Keys Card */}
        <Card className="overflow-hidden p-0 xl:col-span-7">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--line)] px-4 py-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold">{tr("Khóa API Gateway", "Gateway API Keys")} · {app.name}</h2>
                <StatusBadge tone={app.allow_external_egress ? "green" : "gray"}>
                  {app.allow_external_egress
                    ? tr("Gửi ra provider ngoài: Bật", "External egress: Enabled")
                    : tr("Gửi ra provider ngoài: Tắt", "External egress: Disabled")}
                </StatusBadge>
              </div>
              <p className="mt-0.5 text-xs text-[var(--muted)]">
                {tr("Key đầy đủ chỉ hiển thị một lần ngay sau khi tạo.", "The full key is shown only once, right after creation.")}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {isAdmin && (
                <button className={`${btnGhost} h-8 text-xs`} onClick={() => setConfirmingEgress(true)} disabled={busy}>
                  {app.allow_external_egress ? tr("Tắt gửi ra ngoài", "Disable egress") : tr("Bật gửi ra ngoài", "Enable egress")}
                </button>
              )}
              <button className={`${btnGhost} h-8 text-xs`} onClick={toggleStatus} disabled={busy}>
                {app.status === "active" ? tr("Tắt ứng dụng", "Disable app") : tr("Bật ứng dụng", "Enable app")}
              </button>
              <button className={`${btnPrimary} h-8 text-xs`} disabled={busy || app.status === "disabled"} onClick={() => setGenerating(true)}>
                {tr("+ Tạo key", "+ Generate Key")}
              </button>
            </div>
          </div>

          {app.status === "disabled" && (
            <p role="status" className="my-3 rounded-lg bg-[var(--surface-subtle)] px-3 py-2 text-sm text-[var(--warning)]">
              {tr("Ứng dụng đang tắt. Bật lại để tạo key hoặc dùng key hiện có gọi Gateway.", "This application is disabled. Its API keys cannot call the Gateway. Enable the application to use or create keys.")}
            </p>
          )}
          <DataTable
            rows={keys}
            rowKey={(k) => k.id}
            pageSize={6}
            empty={app.status === "disabled" ? tr("Chưa có key.", "No keys yet.") : tr("Chưa có key nào. Bấm + Tạo key để tạo.", "No keys yet. Press + Generate Key to create one.")}
            columns={[
              { header: tr("Tên", "Name"), cell: (k) => <span className="font-medium">{k.name}</span> },
              { header: tr("Tiền tố", "Prefix"), cell: (k) => <code className="font-mono text-xs">{k.prefix}…</code> },
              { header: tr("Ngày tạo", "Created"), cell: (k) => <span className="text-xs text-[var(--muted)] tabular-nums">{fmtDateTime(k.created_at)}</span> },
              {
                header: tr("Trạng thái", "Status"),
                cell: (k) => (k.revoked_at ? <StatusBadge tone="red">{tr("Đã thu hồi", "Revoked")}</StatusBadge> : app.status === "disabled" ? <StatusBadge tone="gray">{tr("Tạm ngưng", "Paused")}</StatusBadge> : <StatusBadge tone="green">{tr("Đang dùng", "Active")}</StatusBadge>),
              },
              {
                header: tr("Thao tác", "Action"),
                className: "text-right",
                cell: (k) =>
                  k.revoked_at ? (
                    <span className="text-xs text-[var(--muted)]">—</span>
                  ) : (
                    <button className="cursor-pointer text-xs font-semibold text-[var(--error)] hover:underline" onClick={() => setRevoking(k)}>
                      {tr("Thu hồi", "Revoke")}
                    </button>
                  ),
              },
            ]}
          />
        </Card>

        {/* Right: Integration Quickstart */}
        <Card className="flex flex-col gap-3 xl:col-span-5">
          <div id="integration-quickstart" className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold">{tr("Hướng dẫn tích hợp", "Integration Quickstart")}</h2>
              <p className="text-xs text-[var(--muted)]">{app.description || tr("Gọi Gateway API tương thích OpenAI", "OpenAI-compatible Gateway endpoint")}</p>
            </div>
            <div role="tablist" aria-label="SDK" className="inline-flex rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-0.5 text-[11px]">
              {([
                { id: "curl", label: "cURL" },
                { id: "python", label: "Python" },
                { id: "javascript", label: "Node.js" },
              ] as const).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={snippetLang === tab.id}
                  onClick={() => setSnippetLang(tab.id)}
                  className={`cursor-pointer rounded-md px-2 py-1 font-medium transition ${snippetLang === tab.id ? "bg-[var(--surface)] font-semibold text-[var(--ink)] shadow-[var(--shadow-xs)]" : "text-[var(--muted)]"}`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>

          {!guide || !snippets ? (
            <p className="py-6 text-xs text-[var(--muted)]" role="status">{tr("Đang tải hướng dẫn tích hợp…", "Loading integration guide…")}</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[var(--muted)]">
                <span>
                  {tr("Địa chỉ API", "Endpoint")}: <code className="break-all rounded bg-[var(--surface-subtle)] px-1.5 py-0.5 font-mono text-[var(--ink)]">POST {guide.gateway_endpoint}</code>
                </span>
              </div>
              <pre className="flex-1 overflow-x-auto rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3 font-mono text-[11px] leading-relaxed">
                <code>{snippets[snippetLang]}</code>
              </pre>
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-[11px] text-[var(--muted)]">{guide.auth}</span>
                <CopyButton text={snippets[snippetLang]} label={tr("Sao chép", "Copy snippet")} />
              </div>
              <p className="text-[11px] text-[var(--muted)]">
                {tr(
                  "Gateway chưa hỗ trợ streaming, tool calling, định dạng phản hồi ngoài text hoặc nội dung tin nhắn dạng mảng.",
                  "Gateway does not yet support streaming, tool calling, non-text response formats, or message content arrays.",
                )}
              </p>
            </>
          )}
        </Card>
      </div>

      {generating && (
        <GenerateKeyModal
          appId={app.id}
          guide={guide}
          onClose={() => setGenerating(false)}
          onCreated={() => void load()}
          onShowIntegration={() => {
            setGenerating(false);
            setSnippetLang("curl");
            document.getElementById("integration-quickstart")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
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
    </div>
  );
}

const ctrlCls = "h-[34px] rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)]";

export default function ApplicationsPage() {
  const queryClient = useQueryClient();
  const [selectedId, setSelectedId] = useState<string>();
  const [creating, setCreating] = useState(false);
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "disabled">("all");
  const [egressFilter, setEgressFilter] = useState<"all" | "enabled" | "disabled">("all");

  const appsQuery = useQuery({
    queryKey: queryKeys.apps(),
    queryFn: () => f02Api.listApps(),
  });

  const apps = appsQuery.data ?? null;
  const error = appsQuery.error ? msg(appsQuery.error) : "";
  const filtered = (apps ?? []).filter((a) => {
    const q = query.trim().toLowerCase();
    if (q && !a.name.toLowerCase().includes(q) && !a.id.toLowerCase().includes(q)) return false;
    if (statusFilter !== "all" && a.status !== statusFilter) return false;
    if (egressFilter === "enabled" && !a.allow_external_egress) return false;
    if (egressFilter === "disabled" && a.allow_external_egress) return false;
    return true;
  });

  const selected = filtered.find((a) => a.id === selectedId) ?? filtered[0] ?? apps?.find((a) => a.id === selectedId);

  return (
    <div className="space-y-4">
      <PageHeader title={tr("Ứng dụng & API key", "Applications & API Keys")} subtitle={tr("Quản lý ứng dụng nội bộ, Gateway key, quyền egress và snippet tích hợp.", "Manage applications, Gateway keys, egress posture, and integration snippets.")}>
        <button className={btnPrimary} onClick={() => setCreating(true)}>{tr("+ Tạo ứng dụng", "+ Create App")}</button>
      </PageHeader>
      <ErrorNote message={error} />

      <FilterToolbar right={<span>{filtered.length} {tr("ứng dụng", "applications")}</span>}>
        <input
          type="search"
          aria-label={tr("Tìm ứng dụng", "Search applications")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={tr("Tìm tên ứng dụng hoặc ID…", "Search app name or ID…")}
          className={`${ctrlCls} w-64`}
        />
        <select aria-label={tr("Trạng thái", "Status")} className={ctrlCls} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as typeof statusFilter)}>
          <option value="all">{tr("Tất cả trạng thái", "All statuses")}</option>
          <option value="active">{tr("Đang bật", "Active")}</option>
          <option value="disabled">{tr("Đã tắt", "Disabled")}</option>
        </select>
        <select aria-label={tr("Gửi ra ngoài", "Egress")} className={ctrlCls} value={egressFilter} onChange={(e) => setEgressFilter(e.target.value as typeof egressFilter)}>
          <option value="all">{tr("Mọi quyền egress", "All egress")}</option>
          <option value="enabled">{tr("Cho phép gửi ra ngoài", "Egress Enabled")}</option>
          <option value="disabled">{tr("Chỉ nội bộ", "Internal Only")}</option>
        </select>
      </FilterToolbar>

      <Card className="overflow-hidden p-0">
        {apps === null ? (
          <p className="p-5 text-sm text-[var(--muted)]" role="status">{tr("Đang tải…", "Loading…")}</p>
        ) : (
          <DataTable
            rows={filtered}
            rowKey={(a) => a.id}
            pageSize={8}
            selectedKey={selected?.id}
            onRowClick={(a) => setSelectedId(a.id)}
            empty={tr("Chưa có ứng dụng nào. Bấm + Tạo ứng dụng để bắt đầu.", "No applications yet. Press + Create App to start.")}
            columns={[
              {
                header: tr("Ứng dụng", "Application"),
                cell: (a) => (
                  <div>
                    <div className="font-semibold text-[var(--ink)]">{a.name}</div>
                    <div className="font-mono text-[11px] text-[var(--muted)]">{a.id}</div>
                  </div>
                ),
              },
              {
                header: tr("Trạng thái", "Status"),
                cell: (a) => <StatusBadge tone={a.status === "active" ? "green" : "gray"}>{a.status === "active" ? tr("Đang bật", "Active") : tr("Đã tắt", "Disabled")}</StatusBadge>,
              },
              {
                header: tr("Gửi ra ngoài", "External Egress"),
                cell: (a) => (
                  <StatusBadge tone={a.allow_external_egress ? "green" : "gray"}>
                    {a.allow_external_egress ? tr("Cho phép gửi ra ngoài", "Egress Enabled") : tr("Chỉ nội bộ", "Internal Only")}
                  </StatusBadge>
                ),
              },
              {
                header: tr("Ngày tạo", "Created"),
                cell: (a) => <span className="text-xs text-[var(--muted)] tabular-nums">{fmt(a.created_at)}</span>,
              },
              {
                header: tr("Thao tác", "Actions"),
                className: "text-right",
                cell: (a) => (
                  <div className="inline-flex items-center gap-2" onClick={(e) => e.stopPropagation()}>
                    <Link className={`${btnGhost} h-7 px-2.5 text-xs`} href={{ pathname: "/playground", query: { application_id: a.id } }}>
                      {tr("Thử trong Playground", "Try in Playground")}
                    </Link>
                  </div>
                ),
              },
            ]}
          />
        )}
      </Card>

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
        <Card><EmptyState>{tr("Chọn một ứng dụng ở bảng trên để xem key và cấu hình.", "Pick an application above to see its keys and integration.")}</EmptyState></Card>
      ) : null}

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
