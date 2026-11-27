"use client";

import { useQuery } from "@tanstack/react-query";
import { createContext, useContext, useMemo, type ReactNode } from "react";
import { queryKeys } from "@/components/QueryProvider";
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
  const isAdmin = role === "platform_admin";

  const appsQuery = useQuery({
    queryKey: queryKeys.apps(),
    queryFn: () => f02Api.listApps(),
    staleTime: 60_000,
  });

  const publicModelsQuery = useQuery({
    queryKey: queryKeys.publicModels(),
    queryFn: () => f02Api.publicModels(),
    staleTime: 60_000,
  });

  const catalogQuery = useQuery({
    queryKey: [...queryKeys.catalogModels(), "with-providers"] as const,
    enabled: isAdmin,
    staleTime: 60_000,
    queryFn: async () => {
      const [catalog, providers] = await Promise.all([f03Api.models(), f03Api.providers()]);
      const providerById = new Map(providers.items.map(({ id, name }) => [id, name]));
      return catalog.items.map(({ id, model_name, provider_id }) => [
        id,
        `${model_name} · ${providerById.get(provider_id) ?? provider_id}`,
      ] as const);
    },
  });

  const policiesQuery = useQuery({
    queryKey: [...queryKeys.policies(), "with-versions"] as const,
    enabled: isAdmin,
    staleTime: 60_000,
    queryFn: async (): Promise<PolicyVersion[]> => {
      const { items } = await f03Api.policies();
      const histories = await Promise.allSettled(items.map(({ id }) => f03Api.versions(id)));
      return [
        ...items,
        ...histories.flatMap((history) => (history.status === "fulfilled" ? history.value.items : [])),
      ];
    },
  });

  const value = useMemo<DisplayNames>(() => {
    const apps = new Map((appsQuery.data ?? []).map(({ id, name }) => [id, name]));
    const models = new Map(
      (publicModelsQuery.data?.items ?? []).map(({ id, model_name, provider }) => [
        id,
        `${model_name} · ${provider}`,
      ]),
    );
    const catalogModels = new Map(catalogQuery.data ?? []);
    const modelById = new Map([...models, ...catalogModels]);
    const policyByVersion = new Map((policiesQuery.data ?? []).map(({ version, name }) => [version, name]));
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
  }, [appsQuery.data, publicModelsQuery.data, catalogQuery.data, policiesQuery.data]);

  return <DisplayNamesContext.Provider value={value}>{children}</DisplayNamesContext.Provider>;
}

type NameProps = { id?: string | null; fallback?: string; traceNames?: Record<string, string> };

function displayName(id: string, catalogName: string, traceNames?: Record<string, string>) {
  if (catalogName !== id || !traceNames) return catalogName;
  return Object.hasOwn(traceNames, id) ? traceNames[id] : tr("Chưa rõ tên", "Unknown name");
}

export function ModelName({ id, fallback = "N/A", traceNames }: NameProps) {
  const names = useDisplayNames();
  return id ? <span title={id}>{displayName(id, names.model(id), traceNames)}</span> : fallback;
}

export function ApplicationName({ id, fallback = tr("Toàn hệ thống", "Whole system"), traceNames }: NameProps) {
  const names = useDisplayNames();
  return id ? <span title={id}>{displayName(id, names.app(id), traceNames)}</span> : fallback;
}

export function PolicyName({ version, name, fallback = "N/A" }: {
  version?: string | null; name?: string | null; fallback?: string;
}) {
  const names = useDisplayNames();
  return version ? <span title={version}>{names.policy(version, name)}</span> : fallback;
}
