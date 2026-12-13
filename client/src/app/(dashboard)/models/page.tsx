"use client";

import { useCallback, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, PageHeader, SegmentTabs, btnGhost } from "@/components/ui";
import { f03Api, messageOf, type CatalogModel, type Provider } from "@/lib/f03Api";
import { ModelsPanel, ProvidersPanel } from "./catalog-panel";
import { tr } from "@/lib/i18n";

async function loadCatalog() {
  const [models, providers] = await Promise.all([f03Api.models(), f03Api.providers()]);
  return { models: models.items, providers: providers.items };
}

function CatalogPage() {
  const [data, setData] = useState<{ models: CatalogModel[]; providers: Provider[] }>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);
  const [tab, setTab] = useState<"models" | "providers">("models");
  const [toast, setToast] = useState<{ message: string } | null>(null);

  function notify(message: string) {
    setToast({ message });
  }

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => {
      setToast((current) => current === toast ? null : current);
    }, 6000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    let mounted = true;
    loadCatalog().then((value) => { if (mounted) setData(value); })
      .catch((reason: unknown) => { if (mounted) setError(messageOf(reason)); });
    return () => { mounted = false; };
  }, [attempt]);

  const refresh = useCallback(async () => {
    try {
      setData(await loadCatalog());
      setError("");
    } catch (reason) {
      setError(messageOf(reason));
    }
  }, []);

  return <div className="space-y-5">
    <PageHeader title="Models" subtitle={tr("Danh mục model, giá và nhà cung cấp dùng cho định tuyến.", "Model catalog, prices and providers used for routing.")} />
    <SegmentTabs label="Models" value={tab} onChange={setTab} options={[
      { id: "models", label: `Models${data ? ` · ${data.models.length}` : ""}` },
      { id: "providers", label: `Providers${data ? ` · ${data.providers.length}` : ""}` },
    ]} />
    <ErrorNote message={error} />
    {error && <button className={btnGhost} type="button" onClick={() => { setError(""); retry((n) => n + 1); }}>{tr("Thử tải lại", "Try reloading")}</button>}
    {!data && !error && <p role="status">{tr("Đang tải catalog…", "Loading catalog…")}</p>}
    {data && <>
      {tab === "models" ? <ModelsPanel models={data.models} providers={data.providers} refresh={refresh} onSuccess={notify} />
        : <ProvidersPanel providers={data.providers} refresh={refresh} onSuccess={notify} />}
    </>}
    {typeof document !== "undefined" && createPortal(
      <div className="pointer-events-none fixed right-3 top-3 z-50 w-[min(24rem,calc(100%-1.5rem))]">
        <div className={toast ? "pointer-events-auto flex items-start gap-2 rounded-lg border border-[var(--success)]/30 bg-[var(--success-bg)] px-3 py-2 text-[var(--success)] shadow-md" : ""}>
          <p role="status" aria-atomic="true" className="min-w-0 flex-1 break-words text-sm font-medium">
            {toast && <><span aria-hidden="true" className="mr-2">✓</span>{toast.message}</>}
          </p>
          {toast && <button type="button" className="shrink-0 rounded px-1.5 text-lg leading-5"
            aria-label={tr("Đóng thông báo", "Dismiss notification")} onClick={() => setToast(null)}>
            ×
          </button>}
        </div>
      </div>, document.body,
    )}
  </div>;
}

export default function ModelsPage() {
  return useSessionUser()?.role === "platform_admin"
    ? <CatalogPage />
    : <p role="alert">{tr("Trang Models dành cho Platform Admin.", "The Models page is for Platform Admins.")}</p>;
}
