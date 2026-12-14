import { tr } from "./i18n";

/** Mã lý do loại model của SmartRouter (candidate_filter.py) kèm nhãn và hướng xử lý. Test khóa danh sách này với backend. */
const REASONS = {
  model_disabled_or_unavailable: [
    "Model đang tắt hoặc chưa sẵn sàng", "Model is disabled or unavailable",
    "Platform Admin bật model và kiểm tra provider ở Models.", "A Platform Admin enables the model and checks the provider under Models.",
  ],
  blocked_by_guardrail_policy: [
    "Model bị Guardrail Policy chặn", "Model is blocked by a Guardrail Policy",
    "Gỡ model khỏi danh sách chặn ở Guardrail Policy của app.", "Remove the model from the app's Guardrail Policy block list.",
  ],
  provider_circuit_open: [
    "Provider đang tạm ngắt do lỗi liên tiếp", "Provider is temporarily cut off after repeated errors",
    "Chờ provider hồi phục rồi thử lại, hoặc thêm model của provider khác.", "Wait for the provider to recover and retry, or add a model from another provider.",
  ],
  provider_not_bound: [
    "Provider chưa được gắn vào gateway", "Provider is not bound to the gateway",
    "Platform Admin cấu hình key provider ở server rồi kích hoạt lại policy.", "A Platform Admin configures the provider key on the server and reactivates the policy.",
  ],
  model_not_bound: [
    "Model chưa được gắn vào policy đang chạy", "Model is not bound to the active policy",
    "Thêm model vào Routing Policy rồi kích hoạt.", "Add the model to the Routing Policy and activate it.",
  ],
  external_egress_denied: [
    "App chưa được phép gửi dữ liệu ra provider ngoài", "The app is not allowed to send data to external providers",
    "Platform Admin bật quyền egress cho app ở Applications & Keys.", "A Platform Admin enables egress for the app under Applications & Keys.",
  ],
  not_in_allowed_models: [
    "Model không nằm trong danh sách model được phép", "Model is not in the allowed models list",
    "Thêm model vào danh sách được phép của policy.", "Add the model to the policy's allowed list.",
  ],
  not_in_allowed_providers: [
    "Provider không nằm trong danh sách provider được phép", "Provider is not in the allowed providers list",
    "Thêm provider vào danh sách được phép của policy.", "Add the provider to the policy's allowed list.",
  ],
  vision_not_supported: [
    "Model không hỗ trợ ảnh", "Model does not support images",
    "Dùng model có khả năng xử lý ảnh hoặc bỏ ảnh khỏi request.", "Use a vision-capable model or remove the image from the request.",
  ],
  audio_not_supported: [
    "Model không hỗ trợ âm thanh", "Model does not support audio",
    "Dùng model có khả năng xử lý âm thanh hoặc bỏ âm thanh khỏi request.", "Use an audio-capable model or remove the audio from the request.",
  ],
  text_not_supported: [
    "Model không hỗ trợ văn bản", "Model does not support text",
    "Kiểm tra khả năng của model ở Models.", "Check the model's capabilities under Models.",
  ],
  function_calling_not_supported: [
    "Model không hỗ trợ gọi hàm (tools)", "Model does not support function calling",
    "Thêm model có function calling hoặc bỏ tools khỏi request.", "Add a model with function calling or drop the tools from the request.",
  ],
  structured_output_not_supported: [
    "Model không hỗ trợ đầu ra có cấu trúc", "Model does not support structured output",
    "Thêm model hỗ trợ response_format hoặc bỏ response_format khỏi request.", "Add a model that supports response_format or drop it from the request.",
  ],
  context_window_exceeded: [
    "Request vượt cửa sổ ngữ cảnh của model", "The request exceeds the model's context window",
    "Rút gọn prompt hoặc thêm model có ngữ cảnh lớn hơn.", "Shorten the prompt or add a model with a larger context window.",
  ],
  max_output_tokens_exceeded: [
    "Số token đầu ra yêu cầu vượt giới hạn của model", "Requested output tokens exceed the model limit",
    "Giảm max_tokens hoặc thêm model cho phép đầu ra dài hơn.", "Lower max_tokens or add a model that allows longer output.",
  ],
  estimated_cost_exceeds_budget: [
    "Chi phí ước tính vượt ngân sách của policy", "Estimated cost exceeds the policy budget",
    "Tăng ngân sách trong policy hoặc rút gọn request.", "Raise the policy budget or shorten the request.",
  ],
} as const;

export const NO_ROUTE_REASON_CODES: readonly string[] = Object.keys(REASONS);

export type ExclusionText = { known: boolean; label: string; action: string };

export function describeExclusion(code: string): ExclusionText {
  const row = (REASONS as Record<string, readonly string[]>)[code];
  if (!row) {
    return { known: false, label: code, action: tr("Kiểm tra cấu hình model và policy của app.", "Check the app's model and policy configuration.") };
  }
  return { known: true, label: tr(row[0], row[1]), action: tr(row[2], row[3]) };
}

export type NoRouteDetails = {
  excludedReasons: { code: string; count: number }[];
  excludedModels: { model_id: string; reason: string }[];
};

/** Đọc `error.details` của NO_ROUTE; trả null nếu không phải lỗi không còn model hợp lệ. */
export function readNoRoute(error: unknown): { requestId?: string; details: NoRouteDetails | null } | null {
  const err = error as { code?: unknown; message?: unknown; requestId?: string; details?: unknown } | null;
  if (!err || (err.code !== "NO_ROUTE" && !(typeof err.message === "string" && /No registered model satisfies/i.test(err.message)))) return null;
  const d = err.details as { reason?: unknown; excluded_reasons?: unknown; excluded_models?: unknown } | null | undefined;
  if (!d || d.reason !== "NO_ELIGIBLE_MODEL") return { requestId: err.requestId, details: null };
  const counts = d.excluded_reasons && typeof d.excluded_reasons === "object" ? Object.entries(d.excluded_reasons as Record<string, unknown>) : [];
  const models = Array.isArray(d.excluded_models) ? d.excluded_models : [];
  return {
    requestId: err.requestId,
    details: {
      excludedReasons: counts.map(([code, count]) => ({ code, count: Number(count) || 0 })),
      excludedModels: models.filter((m): m is { model_id: string; reason: string } =>
        !!m && typeof m.model_id === "string" && typeof m.reason === "string"),
    },
  };
}
