"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { ErrorNote, StatusBadge, btnGhost, btnPrimary, input } from "@/components/ui";
import { newIdempotencyKey } from "@/lib/evaluations";
import { messageOf, type PolicyVersion } from "@/lib/f03Api";
import { advisorApi, minimumLiveKeys, type Experiment, type ExperimentAssignmentUnit, type ExperimentInput, type ExperimentMode } from "@/lib/policy-optimization";

const labels = { draft: "Chờ duyệt", running: "Đang chạy", stopped: "Đã dừng", completed: "Đã kết thúc" };
const reasonLabels: Record<string, string> = {
  sample_ratio_mismatch: "Tỷ lệ phân nhóm lệch",
  insufficient_units: "Chưa đủ đơn vị được gán",
  incomplete_execution: "Có request chưa hoàn tất hoặc chạy nhánh khác",
  missing_metric_coverage: "Thiếu độ phủ số liệu",
  report_sample_truncated: "Đã chạm giới hạn mẫu báo cáo",
};
const units = { request: "Theo request", gateway_key: "Theo Gateway key" } as const;
const warningLabels: Record<string, string> = {
  request_unit_shared_clients: "Cùng một client có thể nhận kết quả từ cả hai nhánh A và B.",
};
const metrics = { error_rate: "Tỷ lệ lỗi", p95_ms: "p95", cost_per_request: "Chi phí/request" } as const;
const value = (item: string | number | null, unit = "") => item === null ? "—" : `${item}${unit}`;

export function RoutingExperiments({ app, policies }: { app: string; policies: PolicyVersion[] }) {
  const [open, setOpen] = useState(false);
  const [reports, setReports] = useState<Pick<Experiment, "id" | "status">[]>([]);
  const [selected, select] = useState("");
  const [report, setReport] = useState<Experiment>();
  const [share, setShare] = useState("10");
  const [samples, setSamples] = useState("30");
  const minimumKeys = share && samples && Number(share) > 0 && Number(share) < 100
    ? minimumLiveKeys(Math.round(Number(share) * 100), Number(samples)) : null;
  const [mode, setMode] = useState<ExperimentMode>("live");
  const [assignmentUnit, setAssignmentUnit] = useState<ExperimentAssignmentUnit>("request");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const pending = useRef<{ body: string; value: string } | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    advisorApi.experiments(app).then(({ items }) => {
      if (alive) setReports(items);
    }).catch((reason) => { if (alive) setError(messageOf(reason)); });
    return () => { alive = false; };
  }, [app, open]);

  async function load(id: string) {
    select(id);
    setReport(undefined);
    if (!id) return;
    setBusy(true);
    setError("");
    try {
      setReport(await advisorApi.experiment(app, id));
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const draft = policies.find((policy) => policy.version === fields.get("draft"));
    if (!draft) return;
    const text = (key: string) => String(fields.get(key) ?? "").trim();
    const body: ExperimentInput = {
      policy_id: draft.id, version: draft.version, held_out_run_id: text("run"), mode,
      assignment_unit: mode === "live" ? assignmentUnit : "request",
      eligible_key_ids: mode === "live" ? text("keys").split(/[\s,]+/).filter(Boolean) : [],
      share_bps: Math.round(Number(text("share")) * 100), cost_cap_usd: text("cap"),
      min_samples_per_arm: Number(text("samples")), max_b_error_rate: text("max_error"),
      ends_at: new Date(Date.now() + Number(text("hours")) * 3_600_000).toISOString(),
      primary_metric: text("metric") as ExperimentInput["primary_metric"],
    };
    setBusy(true);
    setError("");
    try {
      const created = await advisorApi.createExperiment(app, body);
      setReports((previous) => [created, ...previous]);
      setReport(created);
      select(created.id);
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  async function decide(action: "start" | "stop") {
    if (!report) return;
    const body = JSON.stringify([report.id, action, reason]);
    if (pending.current?.body !== body) pending.current = { body, value: newIdempotencyKey() };
    setBusy(true);
    setError("");
    try {
      const updated = await advisorApi.decideExperiment(app, report.id, action, reason, pending.current.value);
      setReport(updated);
      setReports((previous) => previous.map((item) => item.id === updated.id ? updated : item));
      setReason("");
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  const reportUnit = report?.results.assignment_unit ?? report?.manifest.assignment_unit;

  return <details className="rounded-md border border-[var(--line)] p-4" onToggle={(event) => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer font-medium">Thử nghiệm routing A/B</summary>
    {open && <div className="mt-3 space-y-3 text-sm">
      <div className="flex flex-wrap items-end gap-2">
        <label className="min-w-0 flex-1">Thử nghiệm<select className={input} value={selected} disabled={busy} onChange={(event) => void load(event.target.value)}>
          <option value="">Chọn thử nghiệm</option>
          {reports.map((item) => <option key={item.id} value={item.id}>{item.id} · {labels[item.status]}</option>)}
        </select></label>
        {selected && <button className={btnGhost} type="button" onClick={() => void load(selected)} disabled={busy}>Làm mới số liệu</button>}
      </div>
      {report && <div className="space-y-2 rounded-md bg-[var(--soft)] p-3">
        <div className="flex flex-wrap gap-2">
          <StatusBadge tone={report.status === "running" ? "green" : "gray"}>{labels[report.status]}</StatusBadge>
          <span>{report.manifest.mode} · A {report.manifest.a.version}, B {report.manifest.b.version} · {report.manifest.share_bps / 100}% B · {reportUnit && units[reportUnit]}</span>
        </div>
        <p>Chi phí đã dùng và dự trù {report.cost_committed} / {report.manifest.cost_cap_usd} USD · Hết hạn {new Date(report.manifest.ends_at).toLocaleString("vi-VN")}</p>
        {report.results.reservations && !report.results.cost_coverage_complete && <p>
          Chi phí chưa đủ dữ liệu. Đang dự trù {report.results.reservations.pending} lượt, thiếu usage {report.results.reservations.unknown_usage} lượt.
        </p>}
        {report.stop_reason && <p>Lý do dừng: {report.stop_reason}</p>}
        <div className="overflow-x-auto"><table className="w-full min-w-[35rem] text-left">
          <thead><tr><th>Nhánh</th><th>Đơn vị gán</th><th>Đã phục vụ</th><th>Lỗi</th><th>p95</th><th>USD/request</th><th>Chất lượng</th></tr></thead>
          <tbody>{(["A", "B"] as const).map((name) => {
            const arm = report.results.arms[name];
            return <tr key={name} className="border-t border-[var(--line)]">
              <th>{name}</th>
              <td>{reportUnit === "gateway_key" ? `${arm.assigned_units} key · ` : ""}{arm.assigned_requests} request</td>
              <td>{arm.served_requests}</td>
              <td>{arm.error_rate === null ? "—" : value((arm.error_rate * 100).toFixed(1), "%")} ({arm.completed})</td>
              <td>{value(arm.p95_ms, " ms")} ({arm.latency_coverage}/{arm.completed})</td>
              <td>{value(arm.cost_per_request)} ({arm.cost_coverage}/{arm.completed})</td><td>{value(arm.quality)}</td>
            </tr>;
          })}</tbody>
        </table></div>
        {report.results.warnings?.map((warning) => <p key={warning}>{warningLabels[warning] ?? warning}</p>)}
        {report.results.inconclusive.length ? <p>Chưa kết luận · {report.results.inconclusive.map((reason) => reasonLabels[reason] ?? reason).join(" · ")}</p>
          : <p>Chênh lệch B − A · {metrics[report.manifest.primary_metric]} {value(report.results.primary_metric_delta_b_minus_a)}</p>}
        {(report.status === "draft" || report.status === "running") && <div className="space-y-2">
          <label className="block">Lý do {report.status === "draft" ? "bắt đầu" : "dừng"}
            <input className={input} value={reason} minLength={10} maxLength={500} onChange={(event) => setReason(event.target.value)} />
          </label>
          <button type="button" className={btnPrimary} disabled={busy || reason.trim().length < 10}
            onClick={() => void decide(report.status === "draft" ? "start" : "stop")}>
            {report.status === "draft" ? "Xác nhận bắt đầu thử" : "Xác nhận dừng thử"}
          </button>
        </div>}
        <Link className={btnGhost} href={`/policies?policy_id=${report.manifest.b.policy_id}&policy_version=${report.manifest.b.version}`}>
          Xem phiên bản B trong Policies
        </Link>
      </div>}
      <details>
        <summary className="cursor-pointer">Tạo thử nghiệm</summary>
        <form onSubmit={create} className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          <label>Policy B<select className={input} name="draft" defaultValue="" required>
            <option value="" disabled>Chọn phiên bản draft</option>
            {policies.filter((policy) => !["active", "superseded"].includes(policy.status)).map((item) => <option key={item.version} value={item.version}>
              {item.name} · {item.version}
            </option>)}
          </select></label>
          <label>ID run held-out<input className={input} name="run" required /></label>
          <label>Chế độ<select className={input} value={mode} onChange={(event) => setMode(event.target.value as ExperimentMode)}>
            <option value="live">Live</option><option value="fixture">Fixture</option>
          </select></label>
          {mode === "live" && <>
            <label>Đơn vị gán<select className={input} value={assignmentUnit}
              onChange={(event) => setAssignmentUnit(event.target.value as ExperimentAssignmentUnit)}>
              {Object.entries(units).map(([unit, label]) => <option key={unit} value={unit}>{label}</option>)}
            </select></label>
            <label>ID các Gateway key đủ điều kiện
              <input className={input} name="keys" required={assignmentUnit === "gateway_key"} />
              {assignmentUnit === "request"
                ? <small>Để trống thì mọi Gateway key đang hiệu lực của app đều tham gia.</small>
                : minimumKeys !== null && <small>Tối thiểu {minimumKeys} key khác nhau. Manifest hỗ trợ tối đa 100 key.</small>}
            </label>
          </>}
          <label>Tỷ lệ B (%)<input className={input} name="share" type="number" value={share} onChange={(event) => setShare(event.target.value)} min=".01" max="99.99" step=".01" required /></label>
          <label>Trần chi phí B (USD)<input className={input} name="cap" type="number" min=".00000001" step="any" required /></label>
          <label>Thời gian (giờ)<input className={input} name="hours" type="number" defaultValue="24" min="1" max="336" required /></label>
          <label>Đơn vị tối thiểu mỗi nhánh<input className={input} name="samples" type="number" value={samples} onChange={(event) => setSamples(event.target.value)} min="2" max="10000" required /></label>
          <label>Ngưỡng tỷ lệ lỗi B<input className={input} name="max_error" type="number" defaultValue=".20" min=".001" max="1" step="any" required /></label>
          <label>Chỉ số chính<select className={input} name="metric">
            {Object.entries(metrics).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <button type="submit" className={btnGhost} disabled={busy}>Lưu manifest thử nghiệm</button>
        </form>
      </details>
      <ErrorNote message={error} />
    </div>}
  </details>;
}

