import { tr } from "./i18n";
import { levelLabel } from "./routingLevels";

/** Phần GatewayMetadata mà các hàm dưới đây đọc; không suy diễn thêm ngoài dữ liệu backend đã trả. */
export type ReasonInput = {
  routing_reason: string | null;
  routing_decision?: {
    strategy: string;
    decision: { source: string; selection_probability: number | null; candidate_count: number };
    selected_model: string;
  } | null;
};
export type AttemptLike = { model_id?: string; status: string; error_code?: string | null; latency_ms?: number | null };

/** Quyết định của router IRT (chiến lược `irt_router_v3:<chế độ>`); trace cũ thời Jev thì false. */
export function isIrtDecision(rd: { strategy: string } | null | undefined): boolean {
  return !!rd && rd.strategy.startsWith("irt_router");
}

const STRATEGIES: Record<string, [string, string]> = {
  balanced: ["cân bằng", "balanced"],
  cost_optimized: ["tối ưu chi phí", "cost-optimized"],
  quality_optimized: ["tối ưu chất lượng", "quality-optimized"],
  latency_optimized: ["tối ưu độ trễ", "latency-optimized"],
  custom: ["tùy chỉnh", "custom"],
};
export function strategyLabel(value: string): string {
  if (value.startsWith("irt_router")) {
    const mode = value.split(":")[1];
    if (mode === "tool_loop") return tr("Giữ model khi gọi công cụ", "Keep model for tool calls");
    if (mode === "single_candidate") return tr("Chỉ một model phù hợp", "Single eligible model");
    if (mode === "router_unavailable") return tr("Dùng model mặc định", "Use default model");
    return mode ? levelLabel(mode) : "IRT Router";
  }
  const key = value.includes(":") ? value.split(":").pop()! : value;
  const row = STRATEGIES[key];
  return row ? tr(row[0], row[1]) : key;
}

const LEGACY: Record<string, [string, string]> = {
  "Hard reasoning task; quality-first policy": ["Tác vụ suy luận khó; policy ưu tiên chất lượng.", "Hard reasoning task; the policy prefers quality."],
  "Difficulty-based routing": ["Định tuyến theo độ khó của prompt.", "Routed by prompt difficulty."],
  "Policy default for uncertain prompt": ["Chưa rõ độ khó của prompt; dùng mặc định của policy.", "Prompt difficulty unclear; the policy default was used."],
  "Model specified by caller": ["Người gọi chỉ định model.", "The caller specified the model."],
  "Small LLM classification": ["Một model nhỏ phân loại độ khó của prompt.", "A small model classified the prompt difficulty."],
  "Low classifier confidence; policy safe route": ["Bộ phân loại chưa đủ tin cậy; dùng tuyến an toàn của policy.", "Classifier confidence was low; the policy's safe route was used."],
};
const JEV = new Set(["Dynamic Jev smart routing", "Single eligible model (Jev bypassed)", "Deterministic policy fallback"]);
const IRT = new Set(["IRT router v3", "IRT router unavailable; default model"]);

/** Câu "Lý do chọn". Chuỗi lạ hoặc thiếu dữ liệu thì trả nguyên giá trị backend, không đoán. */
export function routingReasonText(meta: ReasonInput, modelLabel: (id: string) => string = (id) => id): string | null {
  const rd = meta.routing_decision;
  if (rd?.decision.source === "tool_loop") {
    const model = modelLabel(rd.selected_model);
    return tr(`Giữ ${model} vì đang xử lý dở việc này (nhận kết quả tool).`, `Kept ${model}: it is still working on this task (tool results).`);
  }
  if (rd && IRT.has(meta.routing_reason ?? "")) {
    const model = modelLabel(rd.selected_model);
    const mode = levelLabel(rd.strategy.split(":")[1] ?? "");
    const p = rd.decision.selection_probability;
    const n = rd.decision.candidate_count;
    if (rd.decision.source !== "irt_router") {
      return tr("Router IRT không khả dụng. Gateway dùng model mặc định rồi xếp theo chi phí và độ trễ.",
        "The IRT router was unavailable. The gateway used the default model, then ranked by cost and latency.");
    }
    return p == null
      ? tr(`IRT Router chọn ${model} trong ${n} model, mức ${mode}.`, `IRT Router chose ${model} among ${n} models, mode ${mode}.`)
      : tr(`IRT Router chọn ${model} (P đúng ${Math.round(p * 100)}%) trong ${n} model, mức ${mode}.`,
        `IRT Router chose ${model} (P correct ${Math.round(p * 100)}%) among ${n} models, mode ${mode}.`);
  }
  const source = rd && JEV.has(meta.routing_reason ?? "") ? rd.decision.source : null;
  if (rd && source === "jev") {
    const model = modelLabel(rd.selected_model);
    const strategy = strategyLabel(rd.strategy);
    const p = rd.decision.selection_probability;
    const n = rd.decision.candidate_count;
    return p == null
      ? tr(`Jev chọn ${model} trong ${n} model hợp lệ, theo chiến lược ${strategy}.`, `Jev chose ${model} among ${n} eligible models, using the ${strategy} strategy.`)
      : tr(`Jev chọn ${model} với xác suất ${Math.round(p * 100)}% trong ${n} model hợp lệ, theo chiến lược ${strategy}.`,
        `Jev chose ${model} with ${Math.round(p * 100)}% probability among ${n} eligible models, using the ${strategy} strategy.`);
  }
  if (source === "single_candidate") {
    return tr("Chỉ một model đạt mọi ràng buộc của app nên không cần gọi Jev.", "Only one model met all of the app's constraints, so Jev was not called.");
  }
  if (source === "deterministic_fallback") {
    return tr("Jev không khả dụng hoặc trả kết quả không hợp lệ. Gateway chọn theo xếp hạng chi phí và độ trễ của policy.",
      "Jev was unavailable or returned an invalid result. The gateway chose by the policy's cost and latency ranking.");
  }
  const legacy = LEGACY[meta.routing_reason ?? ""];
  return legacy ? tr(legacy[0], legacy[1]) : meta.routing_reason;
}

const ATTEMPT_ERRORS: Record<string, [string, string]> = {
  PROVIDER_ERROR: ["lỗi từ provider", "provider error"],
  ATTEMPT_TIMEOUT: ["hết thời gian chờ", "timed out"],
  SIMULATED_TIMEOUT: ["hết thời gian chờ (giả lập)", "timed out (simulated)"],
  INTERNAL_ERROR: ["lỗi nội bộ", "internal error"],
  OUTPUT_TOKEN_LIMIT: ["chạm giới hạn token đầu ra", "hit the output token limit"],
  EMPTY_COMPLETION: ["trả về nội dung rỗng", "returned an empty completion"],
  PROVIDER_RATE_LIMITED: ["bị giới hạn tần suất", "rate limited"],
  PROVIDER_SERVER_ERROR: ["provider lỗi máy chủ", "provider server error"],
  PROVIDER_CONNECTION_ERROR: ["lỗi kết nối tới provider", "provider connection error"],
  PROVIDER_BAD_REQUEST: ["provider từ chối request", "provider rejected the request"],
  PROVIDER_AUTH_ERROR: ["lỗi xác thực với provider", "provider authentication error"],
  PROVIDER_CONTENT_REJECTED: ["provider từ chối nội dung", "provider rejected the content"],
};
/** Nhãn lỗi của một lượt gọi. Mã lạ hiện nguyên mã. */
export function attemptErrorLabel(code: string): string {
  const row = ATTEMPT_ERRORS[code];
  return row ? tr(row[0], row[1]) : code;
}
export const ATTEMPT_ERROR_CODES: readonly string[] = Object.keys(ATTEMPT_ERRORS);

export type ChainStep = { modelId: string; ok: boolean; outcome: string; latencyMs: number | null };

/** Chuỗi lượt gọi theo thứ tự; null nếu dữ liệu cũ không có model_id. */
export function attemptChain(calls: readonly AttemptLike[] | undefined): ChainStep[] | null {
  if (!calls || calls.length === 0 || calls.some((c) => !c.model_id)) return null;
  return calls.map((c) => ({
    modelId: c.model_id!,
    ok: c.status === "success",
    latencyMs: c.latency_ms ?? null,
    outcome: c.status === "success" ? tr("thành công", "succeeded")
      : c.error_code ? attemptErrorLabel(c.error_code)
        : c.status === "timeout" ? tr("hết thời gian chờ", "timed out") : tr("thất bại", "failed"),
  }));
}

/** GET /admin/router/models: model router IRT chấm điểm được (tên API) và provider router được chọn. */
export type RouterCatalog = { available: boolean; provider_ids: string[]; api_models: string[] };
export type RouterModelStatus = "selectable" | "unknown_to_router" | "not_router_provider" | "router_unavailable" | "checking";
type CatalogRow = { provider_id: string; model_name: string; enabled: boolean; display_name?: string | null };

/** Router có thể chọn model này không. `catalog` undefined: đang hỏi router. */
export function routerModelStatus(model: CatalogRow, catalog: RouterCatalog | undefined): RouterModelStatus {
  if (!catalog) return "checking";
  if (catalog.provider_ids.length && !catalog.provider_ids.includes(model.provider_id)) return "not_router_provider";
  if (!catalog.available) return "router_unavailable";
  return catalog.api_models.includes(model.model_name) ? "selectable" : "unknown_to_router";
}

export function routerModelLabel(status: RouterModelStatus): string {
  switch (status) {
    case "selectable": return tr("Router chọn được", "Router can pick");
    case "unknown_to_router": return tr("Router chưa biết model này", "Unknown to the router");
    case "not_router_provider": return tr("Provider ngoài router", "Not a router provider");
    case "router_unavailable": return tr("Không hỏi được router", "Router unreachable");
    default: return tr("Đang kiểm tra…", "Checking…");
  }
}

/** Model đang bật lên trước, trong đó model router chọn được lên trước nữa, rồi theo tên. */
export function sortCatalogModels<T extends CatalogRow>(models: T[], catalog: RouterCatalog | undefined): T[] {
  const rank = (m: T) => (m.enabled ? 0 : 2) + (routerModelStatus(m, catalog) === "selectable" ? 0 : 1);
  const name = (m: T) => (m.display_name || m.model_name).toLowerCase();
  return [...models].sort((a, b) => rank(a) - rank(b) || name(a).localeCompare(name(b)));
}
