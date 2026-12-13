"use client";

import { useEffect, useState } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { getMetricsSummary, type CostComparison, type MetricsFilters } from "@/lib/observability";
import { costDifference, formatCost, integer } from "../_observability/format";
import { APP_NAME } from "@/lib/brand";
import { tr } from "@/lib/i18n";

type Read = { key: string } & ({ data: CostComparison } | { error: true });

/** So chi phí thật của routing với ước tính "luôn dùng một model" trên cùng các request. */
export function CostComparisonPanel({ token, filters, initial }: {
  token: string;
  filters: MetricsFilters;
  initial: CostComparison;
}) {
  const names = useDisplayNames();
  const [chosen, setChosen] = useState("");
  const [retry, setRetry] = useState(0);
  const [read, setRead] = useState<Read>();
  const { application_id, model_id, from, to } = filters;
  const key = JSON.stringify([token, application_id, model_id, from, to, chosen, retry]);

  useEffect(() => {
    if (!chosen) return;
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]);
    getMetricsSummary(token, { application_id, model_id, from, to, compare_model_id: chosen }, signal)
      .then((summary) => {
        if (controller.signal.aborted) return;
        setRead(summary.cost_comparison ? { key, data: summary.cost_comparison } : { key, error: true });
      })
      .catch(() => { if (!controller.signal.aborted) setRead({ key, error: true }); });
    return () => controller.abort();
  }, [application_id, chosen, from, key, model_id, to, token]);

  const current = read?.key === key ? read : undefined;
  const comparison = !chosen ? initial : current && "data" in current ? current.data : undefined;
  const selected = chosen || initial.model_id || "";
  const options = [...new Set([...initial.candidate_model_ids, ...names.modelIds, ...(selected ? [selected] : [])])];

  return (
    <section
      aria-labelledby="overview-comparison"
      className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4 shadow-[var(--shadow-xs)]"
    >
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id="overview-comparison" className="text-sm font-semibold">
            {tr("Hiệu quả tiết kiệm chi phí", "Cost savings comparison")}
          </h2>
          <p className="mt-0.5 truncate text-xs text-[var(--muted)]">
            {tr("So với luôn dùng", "Compared with always using")}{" "}
            <strong className="text-[var(--ink)]">{selected ? names.model(selected) : tr("một model", "one model")}</strong>
          </p>
        </div>
        <select
          id="compare-model"
          aria-label={tr("Model so sánh", "Comparison model")}
          value={chosen}
          onChange={(event) => setChosen(event.target.value)}
          className="h-8 max-w-44 rounded-lg border border-[var(--line)] bg-[var(--surface)] px-2 text-xs text-[var(--ink)]"
        >
          <option value="">{tr("Đắt nhất trong bộ lọc", "Most expensive in filter")}</option>
          {options.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
        </select>
      </div>

      {chosen && !current && <p className="py-3 text-xs text-[var(--muted)]" role="status">{tr("Đang tính ước tính…", "Calculating estimate…")}</p>}
      {chosen && current && "error" in current && (
        <p className="py-3 text-xs text-[var(--error)]" role="alert">
          {tr("Không tính được ước tính.", "Could not calculate the estimate.")}{" "}
          <button className="font-semibold underline" type="button" onClick={() => setRetry(retry + 1)}>
            {tr("Tải lại", "Reload")}
          </button>
        </p>
      )}
      {comparison && <ComparisonValues comparison={comparison} />}
    </section>
  );
}

function ComparisonValues({ comparison }: { comparison: CostComparison }) {
  const { estimated_cost_usd, actual_cost_usd, coverage } = comparison;
  const difference = costDifference(actual_cost_usd, estimated_cost_usd);
  return (
    <div className="space-y-2.5">
      <dl className="grid grid-cols-3 gap-2 rounded-lg border border-[var(--line)] bg-[var(--surface-subtle)] p-3">
        <div>
          <dt className="text-[11px] text-[var(--muted)]">{tr("Luôn dùng model này", "Fixed model (est.)")}</dt>
          <dd className="mt-0.5 text-sm font-bold tabular-nums">{formatCost(estimated_cost_usd)}</dd>
        </div>
        <div>
          <dt className="text-[11px] text-[var(--muted)]">{APP_NAME}</dt>
          <dd className="mt-0.5 text-sm font-bold text-[var(--brand)] tabular-nums">{formatCost(actual_cost_usd)}</dd>
        </div>
        <div>
          <dt className="text-[11px] text-[var(--muted)]">{tr("Chênh lệch", "Difference")}</dt>
          <dd className="mt-0.5 text-sm font-bold text-[var(--success)] tabular-nums">{difference}</dd>
        </div>
      </dl>
      <p className="text-[11px] leading-relaxed text-[var(--muted)]">
        {coverage.available
          ? tr(`Tính trên ${integer.format(coverage.available)}/${integer.format(coverage.total)} request không qua cache. `, `Based on ${integer.format(coverage.available)}/${integer.format(coverage.total)} non-cached requests. `)
          : tr("Chưa đủ giá hoặc token để so sánh. ", "Not enough price or token data to compare. ")}
        {tr("Ước tính theo token thật của câu trả lời.", "Estimated from actual response tokens.")}
      </p>
    </div>
  );
}
