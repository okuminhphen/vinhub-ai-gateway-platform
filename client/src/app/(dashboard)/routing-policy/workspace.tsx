"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, SegmentTabs, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { PolicyAdvisorPanel } from "../policies/policy-advisor";
import { PoliciesHeader } from "../policies/policies-layout";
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

export function RoutingPolicyWorkspace({ target }: { target?: { policyId: string; policyVersion: string } }) {
  const actorId = useSessionUser()?.id;
  const hideAdvisor = process.env.NEXT_PUBLIC_HIDE_POLICY_TOOLS === "true";
  const view = useSearchParams().get("view") === "advisor" ? "advisor" : "manual";
  const tab = hideAdvisor ? "manual" : view;
  const [data, setData] = useState<Awaited<ReturnType<typeof loadRoutingData>>>();
  const [error, setError] = useState("");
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

  function selectTab(next: "manual" | "advisor") {
    const url = new URL(window.location.href);
    if (next === "advisor") url.searchParams.set("view", "advisor");
    else url.searchParams.delete("view");
    window.history.replaceState(null, "", url);
  }

  return (
    <div className="space-y-5">
      <PoliciesHeader tab="routing" />
      {!hideAdvisor && <SegmentTabs
        label="Routing Policy"
        panelIdPrefix="routing-policy"
        value={tab}
        onChange={selectTab}
        options={[
          { id: "manual", label: tr("Policy thủ công", "Manual policy") },
          { id: "advisor", label: tr("Trợ lý policy", "Policy assistant") },
        ]}
      />}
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
      {hideAdvisor ? (data && <RoutingPoliciesPanel {...data} refresh={refresh} target={target} />) : <>
      <section role="tabpanel" id="routing-policy-manual" aria-labelledby="routing-policy-manual-tab" hidden={tab !== "manual"}>
        {data && tab === "manual" && <RoutingPoliciesPanel {...data} refresh={refresh} target={target} />}
      </section>
      <section role="tabpanel" id="routing-policy-advisor" aria-labelledby="routing-policy-advisor-tab" hidden={tab !== "advisor"}>
        {data && actorId && (
          <PolicyAdvisorPanel apps={data.apps} policies={data.policies.items} actorId={actorId} refresh={refresh} />
        )}
      </section>
      </>}
    </div>
  );
}
