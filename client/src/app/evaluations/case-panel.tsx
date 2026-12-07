import { useEffect, useState } from "react";
import { ModelName } from "@/components/DisplayNames";
import { EvaluationHttpError, type CaseReference, type EvaluationCaseView, type Page, type ReportQuery } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { formatCost, formatLatency } from "../_observability/format";
import { formatQuality, outcomeName, strategyName } from "./evaluation-format";
import styles from "./evaluation.module.css";
import type { ReportAccess } from "./report-access";
import { errorMessage } from "./use-run-history";
import { tr } from "@/lib/i18n";

type Read<T> = { data: T } | { error: string };
const latency = (item: EvaluationCaseView) => formatLatency(item.latency.value === null ? null : Number(item.latency.value));

export function CaseList({ access, query, onCase, onUnavailable }: {
  access: ReportAccess; query: ReportQuery; onCase: (item: CaseReference) => void; onUnavailable?: () => void;
}) {
  const [cursor, setCursor] = useState<string>();
  const [stack, setStack] = useState<(string | undefined)[]>([]);
  const [read, setRead] = useState<Read<Page<EvaluationCaseView>>>();
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    access.cases({ ...query, cursor, limit: 8 }, AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]))
      .then((data) => { if (!controller.signal.aborted) setRead({ data }); })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof EvaluationHttpError && error.status === 404 && onUnavailable) onUnavailable();
        else setRead({ error: errorMessage(error) });
      });
    return () => controller.abort();
  }, [access, cursor, onUnavailable, query, retry]);

  const page = read && "data" in read ? read.data : undefined;
  return <section className={dashboard.panel} aria-label={tr("Danh sách case", "Case list")}>
    <div className={dashboard.panelHeading}><h2>{tr("Danh sách case", "Case list")}</h2>{page && <span>Trang {stack.length + 1}</span>}</div>
    {!read && <p className={dashboard.empty} role="status">{tr("Đang tải case…", "Loading cases…")}</p>}
    {read && "error" in read && <div className={styles.body} role="alert">
      <p>{read.error}</p><button className={styles.button} type="button" onClick={() => { setRead(undefined); setRetry(retry + 1); }}>{tr("Tải lại case", "Reload cases")}</button>
    </div>}
    {page && (page.items.length === 0 ? <p className={dashboard.empty}>{tr("Không có case khớp bộ lọc.", "No cases match the filters.")}</p> : <>
      <div className={dashboard.tableViewport} tabIndex={0} role="region" aria-label={tr("Bảng case", "Case table")}>
        <table className={dashboard.table}>
          <thead><tr><th scope="col">Case</th><th scope="col">{tr("Chiến lược", "Strategy")}</th><th scope="col">{tr("Kết quả", "Result")}</th><th scope="col">Latency</th></tr></thead>
          <tbody>{page.items.map((item) => <tr key={item.request_id}>
            <th scope="row"><button type="button" className={dashboard.textButton} onClick={() => onCase(item)}>{item.case_id}</button><br /><small>{item.task_type ?? tr("Không có nhãn", "No label")}{" "}{tr("· Lần", "· Run")}{" "}{item.repetition}</small></th>
            <td>{strategyName[item.strategy]}</td><td>{outcomeName[item.outcome]}</td><td>{latency(item)}</td>
          </tr>)}</tbody>
        </table>
      </div>
      {(stack.length > 0 || page.next_cursor) && <div className={`${styles.body} ${styles.actions} ${styles.flush}`}>
        <button type="button" disabled={stack.length === 0} onClick={() => {
          setRead(undefined); setCursor(stack.at(-1)); setStack(stack.slice(0, -1));
        }}>{tr("Trang trước", "Previous page")}</button>
        <button type="button" disabled={!page.next_cursor} onClick={() => {
          setRead(undefined); setStack([...stack, cursor]); setCursor(page.next_cursor ?? undefined);
        }}>Trang sau</button>
      </div>}
    </>)}
  </section>;
}

export function CaseDetail({ access, reference, onClose, onUnavailable }: {
  access: ReportAccess; reference: CaseReference; onClose: () => void; onUnavailable?: () => void;
}) {
  const [read, setRead] = useState<Read<EvaluationCaseView>>();
  const [heading, setHeading] = useState<HTMLHeadingElement | null>(null);

  useEffect(() => { heading?.focus(); }, [heading]);
  useEffect(() => {
    const controller = new AbortController();
    access.detail(reference, AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)]))
      .then((data) => { if (!controller.signal.aborted) setRead({ data }); })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        if (error instanceof EvaluationHttpError && error.status === 404 && onUnavailable) onUnavailable();
        else setRead({ error: errorMessage(error) });
      });
    return () => controller.abort();
  }, [access, onUnavailable, reference]);

  const item = read && "data" in read ? read.data : undefined;
  return <section className={dashboard.panel} aria-label={tr(`Chi tiết ${reference.case_id}`, `Details of ${reference.case_id}`)}>
    <div className={dashboard.panelHeading}>
      <h2 ref={setHeading} tabIndex={-1}>{tr("Chi tiết", "Details")}{" "}{reference.case_id}</h2>
      <button className={dashboard.textButton} type="button" onClick={onClose}>{tr("Đóng chi tiết", "Close details")}</button>
    </div>
    <div className={styles.body}>
      {!read && <p role="status">{tr("Đang tải chi tiết…", "Loading details…")}</p>}
      {read && "error" in read && <p role="alert">{read.error}</p>}
      {item && <>
        <p>{strategyName[item.strategy]} · {outcomeName[item.outcome]}{" "}{tr("· Lần", "· Run")}{" "}{item.repetition}</p>
        <dl className={styles.versions}>
          <div><dt>{tr("Model trả lời", "Responding model")}</dt><dd><ModelName id={item.actual_model} /></dd></div>
          <div><dt>{tr("Chất lượng", "Quality")}</dt><dd>{formatQuality(item.quality.value)} · {item.quality.source}</dd></div>
          <div><dt>{tr("Chi phí", "Cost")}</dt><dd>{formatCost(item.cost.value)}</dd></div>
          <div><dt>{tr("Độ trễ", "Latency")}</dt><dd>{latency(item)} · {item.latency.source}</dd></div>
        </dl>
        <p className={styles.muted}>Request <code>{item.request_id}</code>{item.safe_error_code && <> · {item.safe_error_code}</>}</p>
        {item.attempts.length > 0 && <ol className={styles.flush} aria-label={tr("Các lượt gọi model", "Model calls")}>
          {item.attempts.map((attempt) => <li key={attempt.attempt_number}>{attempt.attempt_number}. <ModelName id={attempt.model_id} /> · {outcomeName[attempt.status]} · {formatLatency(attempt.latency_ms)}</li>)}
        </ol>}
      </>}
    </div>
  </section>;
}
