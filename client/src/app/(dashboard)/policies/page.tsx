"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { PoliciesPanel } from "./policies-panel";

async function loadPolicies() {
  const [models, policies, history, apps] = await Promise.all([
    f03Api.models(), f03Api.policies(), f03Api.history(), f02Api.listApps(),
  ]);
  return { models: models.items, policies, history: history.items, apps };
}

function AdminPolicies() {
  const [data, setData] = useState<Awaited<ReturnType<typeof loadPolicies>>>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);

  useEffect(() => {
    let mounted = true;
    loadPolicies().then((value) => { if (mounted) setData(value); })
      .catch((reason: unknown) => { if (mounted) setError(messageOf(reason)); });
    return () => { mounted = false; };
  }, [attempt]);

  const refresh = useCallback(async () => {
    setData(await loadPolicies());
    setError("");
  }, []);

  return <div className="mx-auto w-full max-w-6xl space-y-5">
    <h1 className="text-2xl font-semibold tracking-tight">Policies</h1>
    <ErrorNote message={error} />
    {error && <button className={btnGhost} type="button" onClick={() => { setError(""); retry((n) => n + 1); }}>Thử tải lại</button>}
    {!data && !error && <p role="status">Đang tải policy…</p>}
    {data && <PoliciesPanel {...data} refresh={refresh} />}
  </div>;
}

export default function PoliciesPage() {
  return useSessionUser()?.role === "platform_admin"
    ? <AdminPolicies />
    : <p role="alert">Trang Policies dành cho Platform Admin.</p>;
}
