export const previewEnabled = process.env.NEXT_PUBLIC_F04_PREVIEW === "1";

export const sampleRoles = {
  admin: { label: "Platform Admin", apps: ["app_001", "app_002"] },
  engineer_a: { label: "AI Engineer A", apps: ["app_001"] },
  engineer_b: { label: "AI Engineer B", apps: ["app_002"] },
} as const;

export type SampleRole = keyof typeof sampleRoles;

export function readSampleRole(value: string | null): SampleRole {
  return value === "engineer_a" || value === "engineer_b" ? value : "admin";
}

export function previewRoleQuery(role: SampleRole) {
  return role === "admin" ? undefined : role;
}

export const sampleModels = ["model_balanced", "model_strong"] as const;
export const sampleDates = { from: "2026-11-15", to: "2026-11-18" } as const;
