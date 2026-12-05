"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, PageHeader, SegmentTabs, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { PolicyAdvisorPanel } from "../policies/policy-advisor";
import { RoutingPoliciesPanel } from "./routing-policies-panel";

async function loadRoutingData() {
  const [models, policies, history, apps] = await Promise.all([
    f03Api.models(),
    f03Api.policies(),
    f03Api.history(),
    f02Api.listApps(),
  ]);
  return { models: models.items, policies, history: history.items, apps };
}

function RoutingPolicyWorkspace() {
  const actorId = useSessionUser()?.id;
  const [data, setData] = useState<Awaited<ReturnType<typeof loadRoutingData>>>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"policies" | "advisor">("policies");
  const [attempt, retry] = useState(0);

  useEffect(() => {
    let mounted = true;
    loadRoutingData()
      .then((value) => {
        if (mounted) setData(value);
      })
      .catch((reason: unknown) => {
        if (mounted) setError(messageOf(reason));
      });
    return () => {
      mounted = false;
    };
  }, [attempt]);

  const refresh = useCallback(async () => {
    setData(await loadRoutingData());
    setError("");
  }, []);

  return (
    <div className="space-y-5">
      <PageHeader
        title="Routing Policy"
        subtitle={tr(
          "Định tuyến model theo từng ứng dụng (1 App = 1 Policy), có phiên bản và kích hoạt/khôi phục trực tiếp.",
          "Per-application model routing (1 App = 1 Policy) with immutable versioning and direct activate/rollback.",
        )}
      >
        {data && actorId && (
          <SegmentTabs
            label="Routing Policy"
            value={tab}
            onChange={setTab}
            options={[
              { id: "policies", label: tr("Routing Policies", "Routing Policies") },
              { id: "advisor", label: tr("Trợ lý policy", "Policy assistant") },
            ]}
          />
        )}
      </PageHeader>
      <ErrorNote message={error} />
      {error && (
        <button
          className={btnGhost}
          type="button"
          onClick={() => {
            setError("");
            retry((n) => n + 1);
          }}
        >
          {tr("Thử tải lại", "Try reloading")}
        </button>
      )}
      {!data && !error && <p role="status">{tr("Đang tải Routing Policy…", "Loading Routing Policies…")}</p>}
      {data && tab === "policies" && <RoutingPoliciesPanel {...data} refresh={refresh} />}
      {data && actorId && tab === "advisor" && (
        <PolicyAdvisorPanel apps={data.apps} policies={data.policies.items} actorId={actorId} refresh={refresh} />
      )}
    </div>
  );
}

export default function RoutingPolicyPage() {
  return useSessionUser()?.role === "platform_admin" ? (
    <RoutingPolicyWorkspace />
  ) : (
    <p role="alert">
      {tr("Trang Routing Policy dành cho Platform Admin.", "The Routing Policy page is for Platform Admins.")}
    </p>
  );
}
