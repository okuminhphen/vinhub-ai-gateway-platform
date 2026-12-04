import { btnGhost } from "@/components/ui";
import type { EvaluationRunView } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { runStatus } from "./evaluation-format";
import styles from "./evaluation.module.css";
import { tr } from "@/lib/i18n";

export function RunProgress({ view, stalled, resuming, resumeError, onResume }: {
  view: Exclude<EvaluationRunView, { status: "completed" }>;
  stalled: boolean;
  resuming: boolean;
  resumeError?: string;
  onResume: () => void;
}) {
  const { completed_pairs, expected_pairs } = view.progress;
  const failed = view.status === "failed";
  const canResume = failed ? view.resumable : stalled;
  return <section className={dashboard.panel} aria-label={tr("Trạng thái lượt chạy", "Run status")}>
    <div className={dashboard.panelHeading}><h2>{stalled ? tr("Chưa có tiến độ mới", "No new progress") : runStatus[view.status]}</h2></div>
    <div className={styles.body}>
      <p className={styles.muted}>{view.bindings.dataset_id}/{view.bindings.dataset_version}</p>
      <p role="status">{completed_pairs}/{expected_pairs}{" "}{tr("cặp hoàn tất", "pairs completed")}</p>
      {!failed && <progress className={styles.progress} max={expected_pairs || 1} value={completed_pairs} aria-label={tr("Tiến độ đánh giá", "Evaluation progress")} />}
      {failed && (view.resumable
        ? <p role="alert">{tr("Lượt đánh giá dừng vì lỗi hạ tầng. Kết quả đã lưu được giữ lại.", "The run stopped due to an infrastructure error. Saved results are kept.")}</p>
        : <p role="alert">{tr("Lượt đánh giá dừng vì kết quả không hợp lệ. Bạn có thể chạy lại từ cấu hình.", "The run stopped due to an invalid result. You can rerun it from the setup.")}{" "}<code>{view.safe_error_code}</code></p>)}
      {stalled && <p role="alert">{tr("Trạng thái không đổi trong 10 phút nên trang đã ngừng tự cập nhật.", "No change for 10 minutes, so auto-refresh has stopped.")}</p>}
      {canResume && <>
        <p className={styles.muted}>{tr("Chạy tiếp không gọi lại ca đã gửi đi. Ca đã gửi mà thiếu kết quả được ghi là lỗi.", "Resuming does not resend cases already sent. Sent cases without a result are recorded as errors.")}</p>
        <div><button className={btnGhost} type="button" disabled={resuming} onClick={onResume}>{resuming ? tr("Đang gửi yêu cầu…", "Sending request…") : tr("Chạy tiếp", "Resume")}</button></div>
      </>}
      {resumeError && <p role="alert">{resumeError}</p>}
    </div>
  </section>;
}
