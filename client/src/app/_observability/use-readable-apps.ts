import { useEffect, useState } from "react";
import { f02Api } from "@/lib/f02Api";

export function useReadableApps() {
  const [apps, setApps] = useState<string[]>([]);

  useEffect(() => {
    let active = true;
    f02Api.listApps().then((items) => {
      if (active) setApps(items.map((app) => app.id));
    }).catch(() => {
      if (active) setApps([]);
    });
    return () => { active = false; };
  }, []);

  return apps;
}
