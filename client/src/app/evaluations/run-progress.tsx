import { btnGhost } from "@/components/ui";
import type { EvaluationRunView } from "@/lib/evaluations";
import dashboard from "../_observability/dashboard.module.css";
import { runStatus } from "./evaluation-format";
import styles from "./evaluation.module.css";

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
  return <section className={dashboard.panel} aria-label="Trạng thái lượt chạy">
    <div className={dashboard.panelHeading}><h2>{stalled ? "Chưa có tiến độ mới" : runStatus[view.status]}</h2></div>
    <div className={styles.body}>
      <p className={styles.muted}>{view.bindings.dataset_id}/{view.bindings.dataset_version}</p>
      <p role="status">{completed_pairs}/{expected_pairs} cặp hoàn tất</p>
      {!failed && <progress className={styles.progress} max={expected_pairs || 1} value={completed_pairs} aria-label="Tiến độ đánh giá" />}
      {failed && (view.resumable
        ? <p role="alert">Lượt đánh giá dừng vì lỗi hạ tầng. Kết quả đã lưu được giữ lại.</p>
        : <p role="alert">Lượt đánh giá dừng vì kết quả không hợp lệ. Bạn có thể chạy lại từ cấu hình. <code>{view.safe_error_code}</code></p>)}
      {stalled && <p role="alert">Trạng thái không đổi trong 10 phút nên trang đã ngừng tự cập nhật.</p>}
      {canResume && <>
        <p className={styles.muted}>Chạy tiếp không gọi lại ca đã gửi đi. Ca đã gửi mà thiếu kết quả được ghi là lỗi.</p>
        <div><button className={btnGhost} type="button" disabled={resuming} onClick={onResume}>{resuming ? "Đang gửi yêu cầu…" : "Chạy tiếp"}</button></div>
      </>}
      {resumeError && <p role="alert">{resumeError}</p>}
    </div>
  </section>;
}
