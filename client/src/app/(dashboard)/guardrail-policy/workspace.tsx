"use client";

import { useCallback, useEffect, useState } from "react";
import { ErrorNote, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { guardrailApi } from "@/lib/guardrailApi";
import { tr } from "@/lib/i18n";
import { PoliciesHeader } from "../policies/policies-layout";
import { GuardrailPoliciesPanel } from "./guardrail-policies-panel";

async function loadGuardrailData() {
  const [models, policies, presets, history, apps] = await Promise.all([
    f03Api.models(),
    guardrailApi.policies(),
    guardrailApi.presets(),
    guardrailApi.history(),
    f02Api.listApps(),
  ]);
  return {
    models: models.items,
    policies,
    presets: presets.items,
    history: history.items,
    apps,
  };
}

export function GuardrailPolicyWorkspace() {
  const [data, setData] = useState<Awaited<ReturnType<typeof loadGuardrailData>>>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(0);

  useEffect(() => {
    let mounted = true;
    loadGuardrailData()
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
    setData(await loadGuardrailData());
    setError("");
  }, []);

  return (
    <div className="space-y-5">
      {!data && <PoliciesHeader tab="guardrail" />}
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
      {!data && !error && <p role="status">{tr("Đang tải Guardrail Policy…", "Loading Guardrail Policies…")}</p>}
      {data && <GuardrailPoliciesPanel {...data} refresh={refresh} />}
    </div>
  );
}
