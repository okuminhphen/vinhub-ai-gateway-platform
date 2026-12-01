"use client";

import { useEffect, useState } from "react";
import { useDisplayNames } from "@/components/DisplayNames";
import { getMetricsSummary, type CostComparison, type MetricsFilters } from "@/lib/observability";
import { costDifference, formatCost, integer } from "../_observability/format";
import styles from "../_observability/dashboard.module.css";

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
        <h2 id="overview-comparison">So với luôn dùng {selected ? names.model(selected) : "một model"}</h2>
        <div className={styles.chartField}>
          <label htmlFor="compare-model">Model so sánh</label>
          <select id="compare-model" value={chosen} onChange={(event) => setChosen(event.target.value)}>
            <option value="">Đắt nhất trong bộ lọc</option>
            {options.map((id) => <option key={id} value={id}>{names.model(id)}</option>)}
          </select>
        </div>
      </div>
      {chosen && !current && <p className={styles.empty} role="status">Đang tính ước tính…</p>}
      {chosen && current && "error" in current && (
        <p className={styles.empty} role="alert">
          Không tính được ước tính. <button className={styles.textButton} type="button" onClick={() => setRetry(retry + 1)}>Tải lại</button>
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
      <div><dt>Luôn dùng model này (ước tính)</dt><dd className={styles.comparisonValue}>{formatCost(estimated_cost_usd)}</dd></div>
      <div><dt>Routing, cùng các request</dt><dd className={styles.comparisonValue}>{formatCost(actual_cost_usd)}</dd></div>
      <div><dt>Chênh lệch</dt><dd className={styles.comparisonValue}>{difference}</dd></div>
    </dl>
    <p className={styles.empty}>
      {coverage.available
        ? `Tính trên ${integer.format(coverage.available)}/${integer.format(coverage.total)} request không qua cache. `
        : "Chưa đủ giá hoặc token để so sánh. "}
      Ước tính theo token thật của câu trả lời, chưa tính khác biệt token đầu ra giữa các model.
    </p>
  </>;
}
