"use client";

import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { f02Api, type Role } from "@/lib/f02Api";
import { f03Api, type PolicyVersion } from "@/lib/f03Api";
import { tr } from "@/lib/i18n";

type DisplayNames = {
  appIds: string[];
  modelIds: string[];
  app: (id: string) => string;
  model: (id: string) => string;
  policy: (version: string, suppliedName?: string | null) => string;
};

const identifier = (id: string) => id;
const DisplayNamesContext = createContext<DisplayNames>({
  appIds: [], modelIds: [], app: identifier, model: identifier, policy: identifier,
});

export const useDisplayNames = () => useContext(DisplayNamesContext);

export function DisplayNamesProvider({ role, children }: { role: Role; children: ReactNode }) {
  const pathname = usePathname();
  const [apps, setApps] = useState(() => new Map<string, string>());
  const [models, setModels] = useState(() => new Map<string, string>());
  const [catalogModels, setCatalogModels] = useState(() => new Map<string, string>());
  const [policies, setPolicies] = useState<PolicyVersion[]>([]);

  useEffect(() => {
    let active = true;
    f02Api.listApps()
      .then((items) => { if (active) setApps(new Map(items.map(({ id, name }) => [id, name]))); })
      .catch(() => {});

    f02Api.publicModels()
      .then(({ items }) => {
        if (active) setModels(new Map(items.map(({ id, model_name, provider }) => [id, `${model_name} · ${provider}`])));
      }).catch(() => { if (active) setModels(new Map()); });
    return () => { active = false; };
  }, [pathname]);

  useEffect(() => {
    let active = true;
    if (role === "platform_admin") {
      Promise.all([f03Api.models(), f03Api.providers()]).then(([catalog, providers]) => {
        if (!active) return;
        const providerById = new Map(providers.items.map(({ id, name }) => [id, name]));
        const labels = catalog.items.map(({ id, model_name, provider_id }) => [
          id, `${model_name} · ${providerById.get(provider_id) ?? provider_id}`,
        ] as const);
        setCatalogModels(new Map(labels));
      }).catch(() => {});

      f03Api.policies().then(async ({ items }) => {
        if (!active) return;
        setPolicies(items);
        const histories = await Promise.allSettled(items.map(({ id }) => f03Api.versions(id)));
        if (active) setPolicies([
          ...items,
          ...histories.flatMap((history) => history.status === "fulfilled" ? history.value.items : []),
        ]);
      }).catch(() => {});
    }
    return () => { active = false; };
  }, [role]);

  const value = useMemo<DisplayNames>(() => {
    const modelById = new Map([...models, ...catalogModels]);
    const policyByVersion = new Map(policies.map(({ version, name }) => [version, name]));
    return {
      appIds: [...apps.keys()],
      modelIds: [...modelById].sort((a, b) => a[1].localeCompare(b[1])).map(([id]) => id),
      app: (id) => apps.get(id) ?? id,
      model: (id) => modelById.get(id) ?? id,
      policy: (version, suppliedName) => {
        const name = suppliedName || policyByVersion.get(version);
        return name ? `${name} · ${version}` : version;
      },
    };
  }, [apps, models, catalogModels, policies]);
  return <DisplayNamesContext.Provider value={value}>{children}</DisplayNamesContext.Provider>;
}

export function ModelName({ id, fallback = "N/A" }: { id?: string | null; fallback?: string }) {
  const names = useDisplayNames();
  return id ? <span title={id}>{names.model(id)}</span> : fallback;
}

export function ApplicationName({ id, fallback = tr("Toàn hệ thống", "Whole system") }: { id?: string | null; fallback?: string }) {
  const names = useDisplayNames();
  return id ? <span title={id}>{names.app(id)}</span> : fallback;
}

export function PolicyName({ version, name, fallback = "N/A" }: {
  version?: string | null; name?: string | null; fallback?: string;
}) {
  const names = useDisplayNames();
  return version ? <span title={version}>{names.policy(version, name)}</span> : fallback;
}
