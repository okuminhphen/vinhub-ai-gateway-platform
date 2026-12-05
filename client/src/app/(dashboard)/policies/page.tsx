"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, PageHeader, SegmentTabs, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf, type PolicyVersion } from "@/lib/f03Api";
import { PolicyAdvisorPanel } from "./policy-advisor";
import { PoliciesPanel } from "./policies-panel";
import { tr } from "@/lib/i18n";

async function loadPolicies() {
  const [models, policies, history, apps] = await Promise.all([
    f03Api.models(), f03Api.policies(), f03Api.history(), f02Api.listApps(),
  ]);
  return { models: models.items, policies, history: history.items, apps };
}

function AdminPolicies() {
  const params = useSearchParams();
  const link = [params.get("policy_id"), params.get("policy_version"), params.get("run_id")] as const;
  return <PoliciesWorkspace key={JSON.stringify(link)} policyId={link[0]} version={link[1]} runId={link[2]} />;
}

function PoliciesWorkspace({ policyId, version, runId }: {
  policyId: string | null; version: string | null; runId: string | null;
}) {
  const actorId = useSessionUser()?.id;
  const [linked, setLinked] = useState<{ policy?: PolicyVersion; error?: string }>();
  const hasLink = policyId !== null || version !== null || runId !== null;

  useEffect(() => {
    if (!policyId || !version) return;
    let mounted = true;
    void f03Api.versions(policyId).then(({ items }) => {
      const policy = items.find((item) => item.id === policyId && item.version === version);
      if (!policy) throw new Error(tr("Không tìm thấy đúng phiên bản policy từ liên kết.", "The linked policy version was not found."));
      if (mounted) setLinked({ policy });
    }).catch((reason: unknown) => { if (mounted) setLinked({ error: messageOf(reason) }); });
    return () => { mounted = false; };
  }, [policyId, version]);
  const [data, setData] = useState<Awaited<ReturnType<typeof loadPolicies>>>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"policies" | "advisor">("policies");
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

  const advisorAvailable = Boolean(data && actorId && !hasLink);
  return <div className="space-y-5">
    <PageHeader title="Policies" subtitle={tr("Phiên bản routing policy, kích hoạt có kiểm soát và đề xuất từ trợ lý.", "Routing policy versions, controlled activation and assistant suggestions.")}>
      {advisorAvailable && <SegmentTabs label="Policies" value={tab} onChange={setTab} options={[
        { id: "policies", label: "Policies" },
        { id: "advisor", label: tr("Trợ lý policy", "Policy assistant") },
      ]} />}
    </PageHeader>
    <ErrorNote message={error} />
    {error && <button className={btnGhost} type="button" onClick={() => { setError(""); retry((n) => n + 1); }}>{tr("Thử tải lại", "Try reloading")}</button>}
    {!data && !error && <p role="status">{tr("Đang tải policy…", "Loading policies…")}</p>}
    {hasLink && (!policyId || !version
      ? <ErrorNote message={tr("Liên kết thiếu policy hoặc phiên bản.", "The link is missing a policy or version.")} />
      : linked?.error ? <ErrorNote message={linked.error} />
      : !linked && <p role="status">{tr("Đang mở phiên bản policy từ báo cáo…", "Opening the policy version from the report…")}</p>)}
    {data && actorId && advisorAvailable && tab === "advisor" && <PolicyAdvisorPanel apps={data.apps} policies={data.policies.items} actorId={actorId} refresh={refresh} />}
    {data && (tab === "policies" || !advisorAvailable) && (!hasLink || !policyId || !version || linked) && <PoliciesPanel {...data} refresh={refresh}
      linked={linked?.policy ? { policy: linked.policy, runId: runId ?? "" } : undefined} />}
  </div>;
}

export default function PoliciesPage() {
  return useSessionUser()?.role === "platform_admin"
    ? <Suspense fallback={<p role="status">{tr("Đang mở Policies…", "Opening Policies…")}</p>}><AdminPolicies /></Suspense>
    : <p role="alert">{tr("Trang Policies dành cho Platform Admin.", "The Policies page is for Platform Admins.")}</p>;
}
