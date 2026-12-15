import { tr } from "./i18n";
import { ROUTING_LEVELS } from "./routingLevels";
import type { RoutingLevel } from "./routingLevels";
// F02 API client — Auth, Applications, Keys, Playground (docs/Contracts.md mục 3.1).
// Mặc định gọi backend thật. Đặt NEXT_PUBLIC_F02_MOCK=true để chạy bằng fixture (không cần backend).

export type Role = "ai_engineer" | "platform_admin";
export type AppStatus = "active" | "disabled";
export type User = { id: string; email: string; role: Role };
export type Application = {
  id: string;
  name: string;
  description: string | null;
  status: AppStatus;
  allow_external_egress?: boolean;
  created_at: string;
};
export type KeyMeta = { id: string; name: string; prefix: string; created_at: string; revoked_at: string | null };
export type KeyCreated = { id: string; name: string; key: string; prefix: string; created_at: string };
export type Integration = {
  gateway_endpoint: string;
  models_endpoint: string;
  auth: string;
  sample_key: string;
  sample_curl: string;
};
export type ToolCall = { id: string; type: "function"; function: { name: string; arguments: string } };
export type ChatMessage = {
  role: "system" | "user" | "assistant" | "tool";
  /** null khi model chỉ gọi tool. */
  content: string | null;
  tool_calls?: ToolCall[];
  tool_call_id?: string;
};
export type ToolDefinition = {
  type: "function";
  function: { name: string; description?: string; parameters?: Record<string, unknown>; strict?: boolean };
};
export type RequestOptions = {
  tools?: ToolDefinition[];
  response_format?:
    | { type: "json_object" }
    | { type: "json_schema"; json_schema: { name: string; schema: Record<string, unknown> } };
};
export type ModelLabel = { id: string; model_name: string; provider: string };
export type CallCost = {
  status: "success" | "timeout" | "error" | "cancelled";
  estimated_cost_usd: string | null;
  /** Chỉ Playground/dashboard có; dữ liệu cũ thì vắng. */
  model_id?: string;
  error_code?: string | null;
  latency_ms?: number | null;
};
export type SmartRoutingDecision = {
  request_id: string;
  application_id: string;
  strategy: string;
  selected_model: string;
  selected_provider: string;
  fallback_models: string[];
  decision: {
    source: "irt_router" | "tool_loop" | "jev" | "single_candidate" | "deterministic_fallback" | "explicit_model";
    selection_probability: number | null;
    candidate_probabilities: Record<string, number>;
    candidate_count: number;
    eligible_models: string[];
    policy_version: string | null;
    estimated_cost_usd: string | null;
    predicted_latency_ms: number | null;
    measured_quality_score: number | null;
    routing_cost_usd: string | null;
  };
  decision_reasons: string[];
  excluded_models: { model_id: string; reason: string }[];
  routing_latency_ms: number;
  status: "success" | "fallback" | "error";
};
export type GatewayMetadata = {
  request_id: string;
  task_type: string | null;
  difficulty: string | null;
  classification_confidence: number | null;
  selected_model: string | null;
  actual_model: string | null;
  policy_version: string | null;
  policy_name?: string | null;
  difficulty_source?: "explicit" | null;
  routing_reason: string | null;
  fallback_used: boolean;
  latency_ms: number | null;
  estimated_cost_usd: string | null;
  recorded_cost_usd?: string | null;
  call_costs?: { generation: CallCost[]; classifier: CallCost[] };
  /** Gateway safety signals, e.g. "prompt_injection". Recorded only; the request still runs. */
  safety_flags?: string[];
  routing_decision?: SmartRoutingDecision | null;
};
/** Model và chi phí ước tính ở một mức độ; chỉ hỏi router, chưa gọi model. */
export type LevelChoice = { level: RoutingLevel; model: string; estimated_cost_usd: string | null; source: string };
export type Completion = {
  id: string;
  model: string;
  choices: { index: number; message: ChatMessage; finish_reason: string }[];
  usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number } | null;
  gateway_metadata: GatewayMetadata;
};

export class ApiClientError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId?: string,
    public details?: unknown,
  ) {
    super(message);
  }
}

export const USE_MOCK = process.env.NEXT_PUBLIC_F02_MOCK === "true";
const apiBase = (process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000").replace(/\/+$/, "");
const TOKEN_KEY = "p135.f02.token";

export function getToken(): string | null {
  try {
    return sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}
export function setToken(token: string | null) {
  try {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* sessionStorage không khả dụng: bỏ qua, phiên sẽ mất khi tải lại */
  }
}

export async function requestApi<T>(method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  const token = getToken();
  let res: Response;
  try {
    res = await fetch(`${apiBase}/api/v1${path}`, {
      method,
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...headers,
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(120_000),
    });
  } catch {
    throw new ApiClientError(0, "NETWORK", tr("Không kết nối được với máy chủ. Vui lòng thử lại.", "Could not reach the server. Please try again."));
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    const err = data?.error;
    throw new ApiClientError(
      res.status,
      err?.code ?? "INTERNAL_ERROR",
      err?.message ?? tr("Yêu cầu không thành công.", "The request failed."),
      data?.request_id ?? res.headers.get("x-request-id") ?? undefined,
      err?.details,
    );
  }
  return data as T;
}

const real = {
  async login(email: string, password: string) {
    const r = await requestApi<{ access_token: string }>("POST", "/auth/login", { email, password });
    setToken(r.access_token);
  },
  me: () => requestApi<User>("GET", "/auth/me"),
  listApps: () => requestApi<Application[]>("GET", "/applications"),
  createApp: (name: string, description: string | null) =>
    requestApi<Application>("POST", "/applications", { name, description }),
  updateApp: (id: string, patch: Partial<Pick<Application, "name" | "description" | "status" | "allow_external_egress">>) =>
    requestApi<Application>("PATCH", `/applications/${id}`, patch),
  listKeys: (appId: string) => requestApi<KeyMeta[]>("GET", `/applications/${appId}/keys`),
  createKey: (appId: string, name: string) => requestApi<KeyCreated>("POST", `/applications/${appId}/keys`, { name }),
  revokeKey: (keyId: string) => requestApi<void>("DELETE", `/keys/${keyId}`),
  integration: (appId: string) => requestApi<Integration>("GET", `/applications/${appId}/integration`),
  publicModels: () => requestApi<{ items: ModelLabel[] }>("GET", "/models"),
  playgroundModels: (appId: string) =>
    requestApi<{ items: string[] }>("GET", `/applications/${encodeURIComponent(appId)}/playground/models`),
  playground: (appId: string, messages: ChatMessage[], model = "auto", options: RequestOptions = {}, level?: RoutingLevel) =>
    requestApi<Completion>("POST", `/applications/${encodeURIComponent(appId)}/playground`,
      { messages, model, ...options, ...(level ? { routing_mode: level } : {}) }),
  playgroundLevels: (appId: string, messages: ChatMessage[], options: RequestOptions = {}) =>
    requestApi<{ items: LevelChoice[] }>("POST", `/applications/${encodeURIComponent(appId)}/playground/levels`, { messages, ...options }),
  /** Thu hồi phiên phía server (mọi thiết bị) rồi xoá token cục bộ, kể cả khi máy chủ không phản hồi. */
  async logout() {
    try {
      if (getToken()) await requestApi<void>("POST", "/auth/logout");
    } catch {
      /* Token đã hết hạn hoặc mất kết nối: vẫn đăng xuất phía trình duyệt. */
    } finally {
      setToken(null);
    }
  },
};

export type F02Api = typeof real;

// ---- Mock (fixture) — chỉ dùng để dựng UI khi chưa có backend ----
function makeMock(): F02Api {
  const now = () => new Date().toISOString();
  const users: Record<string, { user: User; password: string }> = {
    "engineer.a@example.test": { user: { id: "u1", email: "engineer.a@example.test", role: "ai_engineer" }, password: "engineer-a-pass" },
    "admin@example.test": { user: { id: "u0", email: "admin@example.test", role: "platform_admin" }, password: "admin-pass-123" },
  };
  let current: User | null = null;
  const apps: Application[] = [
    { id: "app_001", name: "IT Helpdesk", description: "Internal IT support application", status: "active", created_at: now() },
  ];
  const keys: Record<string, KeyMeta[]> = { app_001: [] };
  let n = 1;
  const fail = (status: number, code: string, message: string): never => {
    throw new ApiClientError(status, code, message, "req_mock");
  };
  const needUser = () => current ?? fail(401, "UNAUTHORIZED", "Authentication required or invalid credentials");
  const findApp = (id: string) => apps.find((a) => a.id === id) ?? fail(404, "NOT_FOUND", "Resource not found");
  const mockModels = [
    { id: "model_strong", model_name: "Model mạnh", provider: "Giả lập" },
    { id: "model_balanced", model_name: "Model cân bằng", provider: "Giả lập" },
  ];
  const modelsForApp = (appId: string) => {
    needUser();
    if (findApp(appId).status !== "active") fail(409, "CONFLICT", "Application is disabled");
    return mockModels.map(({ id }) => id);
  };
  return {
    async login(email, password) {
      const u = users[email.trim().toLowerCase()];
      if (!u || u.password !== password) fail(401, "UNAUTHORIZED", "Authentication required or invalid credentials");
      current = u.user;
      setToken("mock-token");
    },
    async me() {
      return needUser();
    },
    async listApps() {
      needUser();
      return [...apps];
    },
    async createApp(name, description) {
      needUser();
      if (apps.some((a) => a.name.toLowerCase() === name.trim().toLowerCase())) fail(409, "CONFLICT", "Application name already exists");
      const app: Application = { id: `app_${String(++n).padStart(3, "0")}`, name: name.trim(), description, status: "active", created_at: now() };
      apps.push(app);
      keys[app.id] = [];
      return app;
    },
    async updateApp(id, patch) {
      needUser();
      const app = findApp(id);
      Object.assign(app, Object.fromEntries(Object.entries(patch).filter(([, v]) => v !== undefined)));
      return { ...app };
    },
    async listKeys(appId) {
      needUser();
      findApp(appId);
      return [...(keys[appId] ?? [])];
    },
    async createKey(appId, name) {
      needUser();
      findApp(appId);
      const raw = `gw_mock${Math.random().toString(36).slice(2, 12)}`;
      const meta: KeyMeta = { id: `key_${++n}`, name, prefix: raw.slice(0, 7), created_at: now(), revoked_at: null };
      keys[appId].push(meta);
      return { id: meta.id, name, key: raw, prefix: meta.prefix, created_at: meta.created_at };
    },
    async revokeKey(keyId) {
      needUser();
      for (const list of Object.values(keys)) {
        const k = list.find((x) => x.id === keyId);
        if (k) k.revoked_at = k.revoked_at ?? now();
      }
    },
    async integration() {
      needUser();
      const endpoint = "http://localhost:8000/v1/chat/completions";
      return {
        gateway_endpoint: endpoint,
        models_endpoint: "http://localhost:8000/v1/models",
        auth: "Authorization: Bearer <gateway_api_key>. Key chỉ hiển thị một lần khi tạo.",
        sample_key: "gw_YOUR_GATEWAY_KEY",
        sample_curl: `curl -X POST ${endpoint} \\\n  -H "Authorization: Bearer gw_YOUR_GATEWAY_KEY" \\\n  -H "Content-Type: application/json" \\\n  -d '{"model":"auto","messages":[{"role":"user","content":"Xin chao"}]}'`,
      };
    },
    async publicModels() {
      needUser();
      return { items: mockModels };
    },
    async playgroundModels(appId) {
      return { items: modelsForApp(appId) };
    },
    async playgroundLevels() {
      return { items: ROUTING_LEVELS.map((level, index) => ({
        level, model: index < 3 ? "model_balanced" : "model_strong", estimated_cost_usd: `0.000${index + 1}`, source: "irt_router",
      })) };
    },
    async playground(appId, messages, model = "auto", options = {}) {
      const allowed = modelsForApp(appId);
      const explicit = model !== "auto";
      if (explicit && !allowed.includes(model)) fail(403, "FORBIDDEN", "Model is not allowed for this application");
      const fallback = !explicit && messages.some((m) => m.content?.includes("[fallback]"));
      const selected = explicit ? model : "model_strong";
      const actual = fallback ? "model_balanced" : selected;
      const tool = options.tools?.[0]?.function.name;
      return {
        id: "chatcmpl_mock",
        model: actual,
        choices: [tool && messages.at(-1)?.role === "user"
          ? {
            index: 0, finish_reason: "tool_calls",
            message: { role: "assistant", content: null, tool_calls: [{ id: "call_mock", type: "function", function: { name: tool, arguments: '{"ma_don": "DH123"}' } }] },
          }
          : { index: 0, message: { role: "assistant", content: "[MOCK] Phản hồi mẫu." }, finish_reason: "stop" }],
        usage: { prompt_tokens: 12, completion_tokens: 8, total_tokens: 20 },
        gateway_metadata: {
          request_id: "req_mock_001",
          task_type: explicit ? null : "general",
          difficulty: explicit ? null : fallback ? "hard" : "easy",
          classification_confidence: explicit ? null : 0.9,
          difficulty_source: explicit ? "explicit" : null,
          selected_model: selected,
          actual_model: actual,
          policy_version: "policy_v1",
          policy_name: "Policy mẫu",
          routing_reason: explicit ? "Model specified by caller" : "Định tuyến tự động (giả lập)",
          fallback_used: fallback,
          latency_ms: 120,
          estimated_cost_usd: "0.0001",
          call_costs: { generation: [{ status: "success", estimated_cost_usd: "0.0001" }], classifier: [] },
          safety_flags: [],
        },
      };
    },
    async logout() {
      current = null;
      setToken(null);
    },
  };
}

export const f02Api: F02Api = USE_MOCK ? makeMock() : real;
