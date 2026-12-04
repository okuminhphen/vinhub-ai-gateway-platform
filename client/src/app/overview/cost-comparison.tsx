"use client";

import { useEffect, useState } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { getMetricsSummary, type CostComparison, type MetricsFilters } from "@/lib/observability";
import { costDifference, formatCost, integer } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";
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
    <section className={styles.panel} aria-labelledby="overview-comparison">
      <div className={styles.panelHeading}>
        <h2 id="overview-comparison">{tr("So với luôn dùng", "Compared with always using")}{" "}{selected ? names.model(selected) : tr("một model", "one model")}</h2>
        <div className={styles.chartField}>
          <label htmlFor="compare-model">{tr("Model so sánh", "Comparison model")}</label>
          <select id="compare-model" value={chosen} onChange={(event) => setChosen(event.target.value)}>
            <option value="">{tr("Đắt nhất trong bộ lọc", "Most expensive in filter")}</option>
            {options.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
          </select>
        </div>
      </div>
      {chosen && !current && <p className={styles.empty} role="status">{tr("Đang tính ước tính…", "Calculating estimate…")}</p>}
      {chosen && current && "error" in current && (
        <p className={styles.empty} role="alert">
          {tr("Không tính được ước tính.", "Could not calculate the estimate.")}{" "}<button className={styles.textButton} type="button" onClick={() => setRetry(retry + 1)}>{tr("Tải lại", "Reload")}</button>
        </p>
      )}
      {comparison && <ComparisonValues comparison={comparison} />}
    </section>
  );
}

function ComparisonValues({ comparison }: { comparison: CostComparison }) {
  const { estimated_cost_usd, actual_cost_usd, coverage } = comparison;
  const difference = costDifference(actual_cost_usd, estimated_cost_usd);
  return <>
    <dl className={styles.secondaryMetrics}>
      <div><dt>{tr("Luôn dùng model này (ước tính)", "Always this model (estimate)")}</dt><dd className={styles.comparisonValue}>{formatCost(estimated_cost_usd)}</dd></div>
      <div><dt>{tr("Routing, cùng các request", "Routing, same requests")}</dt><dd className={styles.comparisonValue}>{formatCost(actual_cost_usd)}</dd></div>
      <div><dt>{tr("Chênh lệch", "Difference")}</dt><dd className={styles.comparisonValue}>{difference}</dd></div>
    </dl>
    <p className={styles.empty}>
      {coverage.available
        ? tr(`Tính trên ${integer.format(coverage.available)}/${integer.format(coverage.total)} request không qua cache. `, `Based on ${integer.format(coverage.available)}/${integer.format(coverage.total)} non-cached requests. `)
        : tr("Chưa đủ giá hoặc token để so sánh. ", "Not enough price or token data to compare. ")}
      {tr("Ước tính theo token thật của câu trả lời, chưa tính khác biệt token đầu ra giữa các model.", "Estimated from actual response tokens; differences in output length between models are not included.")}{" "}
    </p>
  </>;
}
