"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, btnGhost } from "@/components/ui";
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

export function RoutingPolicyWorkspace() {
  const actorId = useSessionUser()?.id;
  const [data, setData] = useState<Awaited<ReturnType<typeof loadRoutingData>>>();
  const [error, setError] = useState("");
  const [advisorOpen, setAdvisorOpen] = useState(false);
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

  const libraryToggle = data && actorId && (
    <button type="button" className={btnGhost} onClick={() => setAdvisorOpen((open) => !open)}>
      {advisorOpen ? tr("Quay lại thư viện", "Back to library") : tr("Trợ lý policy", "Policy assistant")}
    </button>
  );
  return (
    <div className="space-y-5">
      {(!data || advisorOpen) && <PoliciesHeader tab="routing" actions={libraryToggle} />}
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
      {data && !advisorOpen && <RoutingPoliciesPanel {...data} refresh={refresh} headerAction={libraryToggle} />}
      {data && actorId && advisorOpen && (
        <PolicyAdvisorPanel apps={data.apps} policies={data.policies.items} actorId={actorId} refresh={refresh} />
      )}
    </div>
  );
}
