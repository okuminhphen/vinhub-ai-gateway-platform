"use client";

import { useState, type FormEvent } from "react";
import { Card, btnGhost, btnPrimary, input } from "@/components/ui";
import { ModelName } from "@/components/DisplayNames";
import type { SimulationScenarioInput } from "@/lib/traceSimulation";
import { tr } from "@/lib/i18n";

export function ScenarioBuilder({
  availableModels,
  customScenarios,
  onAdd,
  onRemove,
  busy,
}: {
  availableModels: string[];
  customScenarios: SimulationScenarioInput[];
  onAdd: (scenario: SimulationScenarioInput) => void;
  onRemove: (id: string) => void;
  busy: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [suitability, setSuitability] = useState(55);
  const [cost, setCost] = useState(30);
  const [latency, setLatency] = useState(15);
  const [costCap, setCostCap] = useState("");
  const [blockedModels, setBlockedModels] = useState<string[]>([]);

  const total = Math.max(1, suitability + cost + latency);
  const normS = (suitability / total).toFixed(2);
  const normC = (cost / total).toFixed(2);
  const normL = (latency / total).toFixed(2);

  function toggleBlocked(modelId: string) {
    setBlockedModels((prev) =>
      prev.includes(modelId) ? prev.filter((id) => id !== modelId) : [...prev, modelId],
    );
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const id = `custom_${Date.now().toString(36)}`;
    const trimmedName = name.trim() || `Custom (${normS}/${normC}/${normL})`;
    const parsedCap = costCap.trim() ? costCap.trim() : null;
    onAdd({
      id,
      name: trimmedName,
      kind: "smart_routing",
      objective: {
        strategy: "custom",
        suitability_weight: Number(normS),
        cost_weight: Number(normC),
        latency_weight: Number(normL),
        allowed_model_ids: [],
        allowed_provider_ids: [],
        max_estimated_cost_usd: parsedCap,
        min_selection_probability: null,
        explicit_fallback_models: [],
      },
      blocked_model_ids: blockedModels,
    });
    setName("");
    setCostCap("");
    setBlockedModels([]);
    setOpen(false);
  }

  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold">
            {tr("Kịch bản What-If tùy chỉnh", "Custom What-If Scenarios")}
          </h3>
          <p className="text-xs text-[var(--muted)]">
            {tr(
              "Thử nghiệm trọng số (Suitability / Cost / Latency), chặn model lỗi hoặc đặt trần chi phí rồi so sánh trực tiếp trên biên Pareto.",
              "Test custom weights, block unstable models, or cap request cost and compare directly on the Pareto frontier.",
            )}
          </p>
        </div>
        <button type="button" className={open ? btnGhost : btnPrimary} onClick={() => setOpen((v) => !v)}>
          {open ? tr("Đóng form", "Close") : tr("+ Thêm kịch bản", "+ Add scenario")}
        </button>
      </div>

      {customScenarios.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {customScenarios.map((sc) => (
            <span
              key={sc.id}
              className="inline-flex items-center gap-2 rounded-full border border-[var(--line)] bg-[var(--canvas)] px-3 py-1 text-xs"
            >
              <span className="font-medium">{sc.name}</span>
              <button
                type="button"
                aria-label={tr(`Xóa kịch bản ${sc.name}`, `Remove scenario ${sc.name}`)}
                className="text-[var(--muted)] hover:text-[var(--error)]"
                onClick={() => onRemove(sc.id)}
                disabled={busy}
              >
                ×
              </button>
            </span>
          ))}
        </div>
      )}

      {open && (
        <form onSubmit={submit} className="grid gap-4 border-t border-[var(--line)] pt-3 md:grid-cols-2">
          <label className="grid gap-1 text-xs font-medium">
            {tr("Tên kịch bản", "Scenario name")}
            <input
              className={input}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={tr("VD: Tiết kiệm mạnh không dùng model chậm", "e.g. Aggressive savings without slow model")}
              maxLength={120}
            />
          </label>

          <label className="grid gap-1 text-xs font-medium">
            {tr("Trần chi phí mỗi request (USD, tùy chọn)", "Max estimated cost / request (USD, optional)")}
            <input
              className={input}
              type="number"
              step="0.0001"
              min="0"
              value={costCap}
              onChange={(e) => setCostCap(e.target.value)}
              placeholder="0.015"
            />
          </label>

          <div className="space-y-2 md:col-span-2">
            <p className="text-xs font-medium">
              {tr("Trọng số tối ưu hóa", "Optimization weights")} ·{" "}
              <code className="text-[var(--brand)]">
                Suitability {normS} / Cost {normC} / Latency {normL}
              </code>
            </p>
            <div className="grid gap-3 sm:grid-cols-3">
              <label className="grid gap-1 text-xs text-[var(--muted)]">
                <span>Suitability ({suitability})</span>
                <input type="range" min={0} max={100} value={suitability} onChange={(e) => setSuitability(Number(e.target.value))} />
              </label>
              <label className="grid gap-1 text-xs text-[var(--muted)]">
                <span>Cost ({cost})</span>
                <input type="range" min={0} max={100} value={cost} onChange={(e) => setCost(Number(e.target.value))} />
              </label>
              <label className="grid gap-1 text-xs text-[var(--muted)]">
                <span>Latency ({latency})</span>
                <input type="range" min={0} max={100} value={latency} onChange={(e) => setLatency(Number(e.target.value))} />
              </label>
            </div>
          </div>

          {availableModels.length > 0 && (
            <div className="space-y-1.5 md:col-span-2">
              <p className="text-xs font-medium">{tr("Loại trừ model (tùy chọn)", "Block models (optional)")}</p>
              <div className="flex flex-wrap gap-2">
                {availableModels.map((modelId) => {
                  const active = blockedModels.includes(modelId);
                  return (
                    <button
                      key={modelId}
                      type="button"
                      onClick={() => toggleBlocked(modelId)}
                      className={`rounded-md border px-2.5 py-1 text-xs transition ${
                        active
                          ? "border-[var(--error)] bg-[var(--error-bg)] text-[var(--error)] line-through"
                          : "border-[var(--line)] bg-[var(--canvas)] text-[var(--ink)] hover:bg-[var(--soft)]"
                      }`}
                    >
                      <ModelName id={modelId} />
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 md:col-span-2">
            <button type="button" className={btnGhost} onClick={() => setOpen(false)}>
              {tr("Hủy", "Cancel")}
            </button>
            <button type="submit" className={btnPrimary} disabled={busy || suitability + cost + latency === 0}>
              {tr("Thêm & Chạy mô phỏng", "Add & Run Simulation")}
            </button>
          </div>
        </form>
      )}
    </Card>
  );
}
