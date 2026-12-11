"use client";

import { useState } from "react";

import { SettingSwitch } from "@/components/SettingSwitch";

export function CatalogStatusField({ name, label, initialValue }: {
  name: string;
  label: string;
  initialValue: boolean;
}) {
  const [enabled, setEnabled] = useState(initialValue);
  return (
    <>
      <input type="hidden" name={name} value={enabled ? "active" : "disabled"} />
      <SettingSwitch label={label} checked={enabled} onChange={setEnabled} />
    </>
  );
}
