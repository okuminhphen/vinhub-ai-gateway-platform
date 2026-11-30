import { useDisplayNames } from "@/components/DisplayNames";

export function useReadableApps() {
  return useDisplayNames().appIds;
}
