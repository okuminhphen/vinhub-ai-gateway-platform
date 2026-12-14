import Link from "next/link";
import type { ReactNode } from "react";
import { describeExclusion } from "../lib/noRoute";
import type { NoRouteDetails } from "../lib/noRoute";
import { tr } from "../lib/i18n";

/** Khối lỗi NO_ROUTE: nêu lý do không còn model hợp lệ, cách sửa và mã request để tra cứu. */
export function NoRouteNotice({ details, requestId, renderModel = (id) => id }: {
  details: NoRouteDetails | null;
  requestId?: string;
  renderModel?: (id: string) => ReactNode;
}) {
  return (
    <div role="alert" className="space-y-2 rounded-md border border-[var(--error)] bg-[var(--error-bg)] px-3 py-2 text-sm text-[var(--error)]">
      <p className="font-semibold">{tr("Không có model nào phù hợp để định tuyến request này.", "No model is eligible to route this request.")}</p>
      {details ? (
        <ul className="space-y-2">
          {details.excludedReasons.map(({ code, count }) => {
            const text = describeExclusion(code);
            const models = details.excludedModels.filter((m) => m.reason === code);
            return (
              <li key={code}>
                <p>{text.label} ({count} model)</p>
                {models.length > 0 && (
                  <p className="text-xs">{models.map((m, i) => <span key={m.model_id}>{i > 0 && ", "}{renderModel(m.model_id)}</span>)}</p>
                )}
                <p className="text-xs">{tr("Cách xử lý", "How to fix")}: {text.action}</p>
              </li>
            );
          })}
        </ul>
      ) : (
        <p>{tr("Ứng dụng chưa có policy định tuyến phù hợp đang chạy. Liên hệ Platform Admin.", "The application has no matching active routing policy. Contact a Platform Admin.")}</p>
      )}
      <p>
        {tr("Kiểm tra ", "Check ")}
        <Link className="underline" href="/applications">{tr("quyền gửi ra ngoài của ứng dụng", "external egress for this application")}</Link>
        {tr(" hoặc ", " or ")}
        <Link className="underline" href="/routing-policy">{tr("chính sách định tuyến", "Routing Policy")}</Link>.
      </p>
      {requestId && <p className="text-xs">{tr("Mã request", "Request ID")}: <code>{requestId}</code></p>}
    </div>
  );
}
