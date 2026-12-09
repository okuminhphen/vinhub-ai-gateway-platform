"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

export const queryKeys = {
  apps: () => ["apps"] as const,
  appDetail: (appId: string) => ["apps", appId] as const,
  publicModels: () => ["public-models"] as const,
  catalogModels: () => ["catalog", "models"] as const,
  catalogProviders: () => ["catalog", "providers"] as const,
  policies: () => ["policies"] as const,
  policyVersions: (policyId: string) => ["policies", policyId, "versions"] as const,
  traceSimulation: (params: Record<string, unknown>) => ["trace-simulation", params] as const,
  traceDiagnostics: (params: Record<string, unknown>) => ["trace-diagnostics", params] as const,
};

export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            gcTime: 5 * 60_000,
            refetchOnWindowFocus: false,
            retry: 1,
          },
        },
      }),
  );

  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
