"use client";

import { useSearchParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { routingPolicyTab } from "@/lib/routing-experiment-links";
import { Card, ErrorNote, SegmentTabs, btnGhost, input } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";
import { RoutingExperiments } from "../policies/routing-experiments";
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
  const tab = routingPolicyTab(useSearchParams().get("view"));
  const [applicationId, setApplicationId] = useState("");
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

  function selectTab(next: "manual" | "experiments") {
    const url = new URL(window.location.href);
    if (next === "experiments") url.searchParams.set("view", "experiments");
    else url.searchParams.delete("view");
    window.history.replaceState(null, "", url);
  }

  return (
    <div className="space-y-5">
      <PoliciesHeader tab="routing" />
      <SegmentTabs
        label="Routing Policy"
        panelIdPrefix="routing-policy"
        value={tab}
        onChange={selectTab}
        options={[
          { id: "manual", label: tr("Policy thủ công", "Manual policy") },
          { id: "experiments", label: tr("Thử nghiệm A/B", "A/B experiments") },
        ]}
      />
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
      <section role="tabpanel" id="routing-policy-manual" aria-labelledby="routing-policy-manual-tab" hidden={tab !== "manual"}>
        {data && tab === "manual" && <RoutingPoliciesPanel {...data} refresh={refresh} target={target} />}
      </section>
      <section role="tabpanel" id="routing-policy-experiments" aria-labelledby="routing-policy-experiments-tab" hidden={tab !== "experiments"}>
        {data && tab === "experiments" && (
          <Card className="space-y-4">
            <label className="flex min-w-0 items-center gap-2 text-sm">
              <span className="shrink-0">{tr("Ứng dụng", "Application")}</span>
              <select className={input} value={applicationId} onChange={(event) => setApplicationId(event.target.value)}>
                <option value="">{tr("Chọn ứng dụng", "Select an application")}</option>
                {data.apps.filter((app) => app.status === "active").map((app) => (
                  <option key={app.id} value={app.id}>{app.name}</option>
                ))}
              </select>
            </label>
            {applicationId && (
              <RoutingExperiments key={applicationId} app={applicationId}
                policies={data.policies.items.filter((policy) => policy.application_id === applicationId)} />
            )}
          </Card>
        )}
      </section>
    </div>
  );
}
