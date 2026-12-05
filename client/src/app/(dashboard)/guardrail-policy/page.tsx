"use client";

import { useCallback, useEffect, useState } from "react";
import { useSessionUser } from "@/components/AppShell";
import { ErrorNote, PageHeader, btnGhost } from "@/components/ui";
import { f02Api } from "@/lib/f02Api";
import { f03Api, messageOf } from "@/lib/f03Api";
import { guardrailApi } from "@/lib/guardrailApi";
import { tr } from "@/lib/i18n";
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

function GuardrailPolicyWorkspace() {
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
      <PageHeader
        title="Guardrail Policy"
        subtitle={tr(
          "Chính sách an toàn AI chuẩn doanh nghiệp theo từng ứng dụng (1 App = 1 Policy): PII, Prompt Injection, Data Egress, DLP & Output Guard.",
          "Enterprise AI guardrails per application (1 App = 1 Policy): PII, Prompt Injection, Data Egress, DLP & Output Guard.",
        )}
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
      {!data && !error && <p role="status">{tr("Đang tải Guardrail Policy…", "Loading Guardrail Policies…")}</p>}
      {data && <GuardrailPoliciesPanel {...data} refresh={refresh} />}
    </div>
  );
}

export default function GuardrailPolicyPage() {
  return useSessionUser()?.role === "platform_admin" ? (
    <GuardrailPolicyWorkspace />
  ) : (
    <p role="alert">
      {tr("Trang Guardrail Policy dành cho Platform Admin.", "The Guardrail Policy page is for Platform Admins.")}
    </p>
  );
}
